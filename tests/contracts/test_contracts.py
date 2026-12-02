import json

import pytest
from pydantic import ValidationError

from verimlops.adapters.fakes import InMemoryExecutor, StaticProposer
from verimlops.contracts.actions import ActionProposal, ExecutionRequest
from verimlops.contracts.common import decode
from verimlops.contracts.examples import diagnosis, incident, proposal, request, state
from verimlops.contracts.incidents import IncidentBundle, agent_payload


def test_valid_incident_round_trip() -> None:
    item = incident()
    assert decode(IncidentBundle, item.model_dump_json()) == item


def test_unknown_field_is_rejected() -> None:
    payload = incident().model_dump(mode="json")
    payload["hidden_root_cause"] = "bad-model"
    with pytest.raises(ValidationError, match="Extra inputs"):
        IncidentBundle.model_validate(payload)


def test_unknown_action_is_rejected() -> None:
    payload = proposal().model_dump(mode="json")
    payload["action"]["action_type"] = "RUN_ARBITRARY_SHELL"
    with pytest.raises(ValidationError):
        ActionProposal.model_validate(payload)


def test_action_specific_fields_are_restricted() -> None:
    payload = proposal().model_dump(mode="json")
    payload["action"]["desired_identity"]["configuration_digest"] = "sha256:" + "9" * 64
    with pytest.raises(ValidationError, match="only change the model"):
        ActionProposal.model_validate(payload)


def test_duplicate_json_key_is_rejected() -> None:
    with pytest.raises(ValueError, match="Duplicate JSON"):
        decode(IncidentBundle, '{"schema_version":"1.0.0","schema_version":"1.0.0"}')


def test_nonstandard_number_is_rejected() -> None:
    with pytest.raises(ValueError, match="Non-standard"):
        decode(IncidentBundle, '{"value":NaN}')


def test_authorization_is_cryptographically_bound_to_proposal() -> None:
    payload = request().model_dump(mode="json")
    payload["proposal"]["rationale"] = "Changed after policy approval."
    with pytest.raises(ValidationError, match="exact proposal"):
        ExecutionRequest.model_validate_json(json.dumps(payload))


def test_agent_payload_has_no_hidden_truth_or_audit_fields() -> None:
    payload = json.loads(agent_payload(incident()))
    serialized = json.dumps(payload).lower()
    assert "root_cause" not in serialized
    assert "audit" not in serialized
    assert "verification" not in serialized


def test_static_proposer_cites_only_available_evidence() -> None:
    proposer = StaticProposer(diagnosis(), proposal())
    assert proposer.propose(incident(), proposer.diagnose(incident())) == proposal()


def test_executor_dry_run_cannot_mutate_state() -> None:
    executor = InMemoryExecutor(state())
    before = executor.state
    result = executor.execute(request(dry_run=True))
    assert result.status == "DRY_RUN"
    assert result.mutation_state == "NOT_APPLIED"
    assert executor.state == before


def test_executor_is_idempotent_for_same_key() -> None:
    executor = InMemoryExecutor(state())
    first = executor.execute(request())
    second = executor.execute(request())
    assert first is second
    assert executor.state.generation == 11


def test_executor_detects_state_conflict() -> None:
    executor = InMemoryExecutor(state().model_copy(update={"record_id": "concurrent-state"}))
    result = executor.execute(request())
    assert result.status == "CONFLICT"
    assert result.mutation_state == "NOT_APPLIED"
