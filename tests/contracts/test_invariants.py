import json
from datetime import timedelta

import pytest
from pydantic import ValidationError

from verimlops.contracts.actions import ActionExecutionRecord
from verimlops.contracts.examples import (
    CONTEXT,
    NOW,
    compensation,
    dataset,
    episode,
    observation,
    outcome,
    probe_window,
    state,
    verification,
)
from verimlops.contracts.experiments import EpisodeResult
from verimlops.contracts.outcomes import RecoveryOutcome, VerificationDecision
from verimlops.contracts.probes import DatasetManifest, ProbeObservation, ProbeWindow


def as_json(model: object) -> dict[str, object]:
    return json.loads(model.model_dump_json())  # type: ignore[attr-defined]


def test_dataset_partitions_are_time_isolated() -> None:
    payload = as_json(dataset())
    payload["partitions"][3]["starts_at"] = payload["partitions"][2]["starts_at"]  # type: ignore[index]
    with pytest.raises(ValidationError, match="overlap"):
        DatasetManifest.model_validate_json(json.dumps(payload))


def test_online_window_rejects_audit_partition() -> None:
    payload = as_json(probe_window())
    payload["witness_partition"] = as_json(dataset())["partitions"][3]  # type: ignore[index]
    with pytest.raises(ValidationError, match="witness"):
        ProbeWindow.model_validate_json(json.dumps(payload))


def test_duplicate_probe_observation_is_rejected() -> None:
    payload = as_json(probe_window())
    payload["offered_requests"] = 2
    payload["observations"].append(payload["observations"][0])  # type: ignore[union-attr,index]
    with pytest.raises(ValidationError, match="Duplicate"):
        ProbeWindow.model_validate_json(json.dumps(payload))


def test_latency_must_match_client_timestamps() -> None:
    payload = as_json(observation())
    payload["latency_ms"] = 1.0
    with pytest.raises(ValidationError, match="Latency"):
        ProbeObservation.model_validate_json(json.dumps(payload))


def test_pass_requires_all_gates_to_pass() -> None:
    payload = as_json(verification())
    payload["gates"][0]["status"] = "FAIL"  # type: ignore[index]
    with pytest.raises(ValidationError, match="every gate"):
        VerificationDecision.model_validate_json(json.dumps(payload))


def test_verified_recovery_requires_sustained_pass() -> None:
    payload = as_json(outcome())
    payload["verification"]["stage"] = "WINDOW"  # type: ignore[index]
    with pytest.raises(ValidationError, match="sustained"):
        RecoveryOutcome.model_validate_json(json.dumps(payload))


def test_configuration_restoration_cannot_claim_verified_service() -> None:
    payload = as_json(outcome())
    payload.update(status="RESTORED_CONFIGURATION", configuration_restored=True)
    with pytest.raises(ValidationError, match="distinct"):
        RecoveryOutcome.model_validate_json(json.dumps(payload))


def test_timeout_must_preserve_unknown_mutation_state() -> None:
    payload = {
        "schema_version": "1.0.0",
        "record_type": "ActionExecutionRecord",
        "record_id": "timeout-record",
        "context": CONTEXT.model_dump(mode="json"),
        "timestamp": (NOW + timedelta(seconds=2)).isoformat(),
        "source": "synthetic-executor",
        "synthetic": True,
        "action_id": "action-001",
        "proposal_id": "proposal",
        "idempotency_key": "idem-timeout",
        "request_digest": "sha256:" + "d" * 64,
        "started_at": NOW.isoformat(),
        "finished_at": (NOW + timedelta(seconds=2)).isoformat(),
        "status": "TIMED_OUT",
        "mutation_state": "NOT_APPLIED",
        "before_snapshot_id": state().record_id,
        "after_snapshot": None,
        "reason_codes": ["PROVIDER_TIMEOUT"],
    }
    with pytest.raises(ValidationError, match="Timeout"):
        ActionExecutionRecord.model_validate_json(json.dumps(payload))


def test_final_audit_requires_evaluator_source() -> None:
    payload = as_json(episode())
    payload["final_audit"]["source"] = "synthetic-member4"  # type: ignore[index]
    with pytest.raises(ValidationError, match="independent evaluator"):
        EpisodeResult.model_validate_json(json.dumps(payload))


def test_complete_episode_example_validates() -> None:
    assert EpisodeResult.model_validate_json(episode().model_dump_json()) == episode()


def test_compensation_targets_known_good_identity() -> None:
    plan = compensation()
    assert plan.action.desired_identity == plan.known_good_snapshot.identity
