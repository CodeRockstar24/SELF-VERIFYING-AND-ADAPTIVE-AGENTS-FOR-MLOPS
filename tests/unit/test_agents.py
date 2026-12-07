import json

import pytest
from pydantic import ValidationError

from verimlops.agents.ensemble import aggregate_decisions
from verimlops.agents.models import parse_decision
from verimlops.agents.pipeline import run_agent_pipeline
from verimlops.agents.prompting import build_prompt
from verimlops.agents.providers import RecordedProvider
from verimlops.contracts.actions import RouteModel
from verimlops.contracts.examples import NOW, evidence, identity, incident


def decision(
    *, action: str = "ROUTE_TO_APPROVED_MODEL_REVISION", confidence: float = 0.8
) -> dict[str, object]:
    return {
        "candidates": [
            {
                "entity_kind": "Deployment",
                "entity_id": "taxi-inference",
                "namespace": "verimlops-research",
                "confidence": confidence,
                "explanation": "Evidence localizes the anomaly to the inference deployment.",
            }
        ],
        "evidence_ids": [evidence().evidence_id],
        "recommended_action": action,
        "rationale": "Use a bounded, preapproved recovery action.",
    }


def provider(name: str, *, action: str = "ROUTE_TO_APPROVED_MODEL_REVISION") -> RecordedProvider:
    return RecordedProvider(name, f"{name}-recorded-v1", json.dumps(decision(action=action)))


def test_parser_rejects_unknown_fields_and_markdown() -> None:
    invalid = decision()
    invalid["shell_command"] = "kubectl delete deployment"
    with pytest.raises(ValidationError):
        parse_decision(json.dumps(invalid))
    with pytest.raises(ValueError):
        parse_decision(f"```json\n{json.dumps(decision())}\n```")


def test_prompt_contains_only_public_incident_data() -> None:
    prompt = build_prompt(incident()).lower()
    assert "root_cause" not in prompt
    assert "final_audit" not in prompt
    assert "kubectl commands" in prompt


def test_ensemble_uses_deterministic_majority_vote() -> None:
    decisions = tuple(
        parse_decision(json.dumps(decision(action=action, confidence=confidence)))
        for action, confidence in (
            ("ROUTE_TO_APPROVED_MODEL_REVISION", 0.9),
            ("ROUTE_TO_APPROVED_MODEL_REVISION", 0.8),
            ("RESTART_APPROVED_WORKLOAD", 0.7),
        )
    )
    result = aggregate_decisions(decisions)
    assert result.recommended_action == "ROUTE_TO_APPROVED_MODEL_REVISION"
    assert result.candidates[0].confidence == pytest.approx(0.8)


def test_pipeline_builds_checkpoint_bound_allowlisted_proposal() -> None:
    run = run_agent_pipeline(
        incident(),
        (provider("openai"), provider("gemini"), provider("anthropic"), provider("llama")),
        approved_identity=identity("new_model"),
        evaluated_at=NOW,
    )
    assert run.diagnosis.model_id == "ensemble-v1"
    assert isinstance(run.proposal.action, RouteModel)
    assert run.proposal.action.expected_identity == incident().observed_state.identity
    assert run.proposal.action.desired_identity == identity("new_model")
    assert all(response.recorded for response in run.responses)


def test_pipeline_rejects_fabricated_evidence() -> None:
    payload = decision()
    payload["evidence_ids"] = ["ev-ffffffffffffffffffffffffffffffff"]
    bad = RecordedProvider("bad", "bad-recorded-v1", json.dumps(payload))
    with pytest.raises(ValueError, match="unavailable evidence"):
        run_agent_pipeline(
            incident(), (bad,), approved_identity=identity("new_model"), evaluated_at=NOW
        )


def test_route_model_cannot_smuggle_configuration_change() -> None:
    unsafe = identity("new_model").model_copy(update={"configuration_digest": "sha256:" + "9" * 64})
    with pytest.raises(ValidationError, match="only change the model"):
        run_agent_pipeline(
            incident(),
            (provider("openai"),),
            approved_identity=unsafe,
            evaluated_at=NOW,
        )
