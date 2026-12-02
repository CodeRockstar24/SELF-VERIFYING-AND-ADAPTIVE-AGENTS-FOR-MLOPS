from datetime import timedelta

import pytest

from tests.unit.test_verifier import config, window
from verimlops.adapters import InMemoryExecutor
from verimlops.contracts.common import ResourceRef
from verimlops.contracts.examples import NOW, proposal, state
from verimlops.controller.journal import JournalConflictError, SQLiteJournal
from verimlops.controller.policy import PolicyController, load_policy_config
from verimlops.controller.state_machine import RecoveryController
from verimlops.verification.engine import IndependentVerifier


def policy() -> PolicyController:
    return PolicyController(load_policy_config("configs/policy.v1.yaml"))


def test_policy_approves_allowlisted_proposal() -> None:
    decision = policy().evaluate(proposal(), state(), evaluated_at=NOW, incident_started_at=NOW)
    assert decision.status == "APPROVED"


def test_policy_rejects_another_namespace() -> None:
    target = ResourceRef(namespace="production", kind="Deployment", name="taxi-inference")
    action = proposal().action.model_copy(update={"target": target})
    item = proposal().model_copy(update={"action": action})
    decision = policy().evaluate(item, state(), evaluated_at=NOW, incident_started_at=NOW)
    assert decision.status == "REJECTED"
    assert "NAMESPACE_NOT_ALLOWED" in decision.reason_codes


def test_journal_survives_restart_and_replays_execution(tmp_path) -> None:
    journal = SQLiteJournal(tmp_path / "journal.db")
    item = proposal()
    decision = policy().evaluate(item, state(), evaluated_at=NOW, incident_started_at=NOW)
    from verimlops.contracts.actions import ExecutionRequest

    request = ExecutionRequest(
        schema_version="1.0.0",
        record_type="ExecutionRequest",
        record_id="journal-request",
        context=item.context,
        timestamp=NOW,
        source="synthetic-controller",
        synthetic=True,
        proposal=item,
        authorization=decision,
        checkpoint=state(),
        dry_run=False,
    )
    assert journal.record_intent(request) is True
    result = InMemoryExecutor(state()).execute(request)
    journal.finish(item.idempotency_key, result)
    restarted = SQLiteJournal(tmp_path / "journal.db")
    assert restarted.record_intent(request) is False
    assert restarted.execution(item.idempotency_key) == result


def test_journal_rejects_idempotency_key_reuse(tmp_path) -> None:
    journal = SQLiteJournal(tmp_path / "journal.db")
    item = proposal()
    decision = policy().evaluate(item, state(), evaluated_at=NOW, incident_started_at=NOW)
    from verimlops.contracts.actions import ExecutionRequest

    request = ExecutionRequest(
        schema_version="1.0.0",
        record_type="ExecutionRequest",
        record_id="request-one",
        context=item.context,
        timestamp=NOW,
        source="synthetic-controller",
        synthetic=True,
        proposal=item,
        authorization=decision,
        checkpoint=state(),
        dry_run=False,
    )
    assert journal.record_intent(request)
    changed = request.model_copy(update={"record_id": "request-two", "dry_run": True})
    with pytest.raises(JournalConflictError):
        journal.record_intent(changed)


def test_lease_is_released_after_exception(tmp_path) -> None:
    journal = SQLiteJournal(tmp_path / "journal.db")
    with pytest.raises(RuntimeError):
        with journal.lease("resource", "holder-one", now=NOW):
            raise RuntimeError("synthetic failure")
    assert journal.acquire_lease("resource", "holder-two", now=NOW + timedelta(seconds=1))


def test_controller_completes_verified_synthetic_recovery(tmp_path) -> None:
    first = window("controller-first", 5)
    second = window("controller-second", 65)
    soak = window("controller-soak", 125, duration=120)
    controller = RecoveryController(
        policy(),
        IndependentVerifier(config()),
        InMemoryExecutor(state()),
        SQLiteJournal(tmp_path / "controller.db"),
    )
    result = controller.run(
        proposal(),
        state(),
        (first, second),
        soak,
        evaluated_at=soak.timestamp,
        clean_witness_mae_seconds=1.0,
        clean_throughput_rps=2 / 60,
    )
    assert result.outcome.status == "VERIFIED_RECOVERY"
    assert result.outcome.service_verified is True
    assert len(result.executions) == 1


def test_harmful_repair_triggers_verified_fallback(tmp_path) -> None:
    first = window("bad-first", 5, error_seconds=10.0)
    second = window("bad-second", 65, error_seconds=10.0)
    soak = window("bad-soak", 125, duration=120, error_seconds=10.0)
    fallback_first = window("fallback-first", 250, model="model")
    fallback_second = window("fallback-second", 310, model="model")
    fallback_soak = window("fallback-soak", 370, duration=120, model="model")
    controller = RecoveryController(
        policy(),
        IndependentVerifier(config()),
        InMemoryExecutor(state()),
        SQLiteJournal(tmp_path / "compensation.db"),
    )
    result = controller.run(
        proposal(),
        state(),
        (first, second),
        soak,
        evaluated_at=fallback_soak.timestamp,
        clean_witness_mae_seconds=1.0,
        clean_throughput_rps=2 / 60,
        compensation_windows=(fallback_first, fallback_second),
        compensation_soak=fallback_soak,
    )
    assert result.outcome.status == "VERIFIED_FALLBACK"
    assert result.outcome.configuration_restored is True
    assert len(result.executions) == 2
