import json
from hashlib import sha256
from unittest.mock import Mock

import pytest

pytest.importorskip("verimlops", reason="Set PYTHONPATH to Member 1's src directory for handoff tests")

from verimlops.contracts import ActionProposal, decode, examples, fingerprint
from verimlops.adapters import InMemoryExecutor
from verimlops.controller.journal import SQLiteJournal
from verimlops.controller.policy import PolicyConfig, PolicyController
from verimlops.controller.state_machine import RecoveryController

from member4.demo import MockProvider, example_reply
from member4.diagnosis.multi_agent import compare
from member4.diagnosis.single_agent import SingleAgent
from member4.proposals.proposal_builder import build_proposal


def make_agent(name, reply):
    return SingleAgent(MockProvider(name, json.dumps(reply)), name, clock=lambda: examples.NOW)


def test_proposal_round_trips_and_runs_through_member1_controller(tmp_path):
    incident = examples.incident()
    reply = example_reply(incident)
    agents = (make_agent("mock-gpt", reply), make_agent("mock-claude", reply))
    diagnosis, runs = compare(incident, agents)
    reversed_diagnosis, _ = compare(incident, agents[::-1])
    assert diagnosis == reversed_diagnosis
    assert {response.model for _, response in runs} == {"mock-gpt", "mock-claude"}
    action = examples.proposal().action
    proposal = build_proposal(incident, diagnosis, action)
    assert build_proposal(incident, diagnosis, action) == proposal
    wire = decode(ActionProposal, proposal.model_dump_json())
    identity = action.desired_identity
    policy = PolicyController(
        PolicyConfig(
            policy_version="member4-handoff-test",
            allowed_namespaces=[incident.resource.namespace],
            allowed_resources=[f"Deployment/{incident.resource.name}"],
            approved_image_digests=[identity.image_digest],
            approved_model_digests=[identity.model_digest],
            approved_feature_schema_digests=[identity.feature_schema_digest],
            approved_configuration_digests=[identity.configuration_digest],
            known_good_identity_digests=[],
            allow_restart=False,
            maximum_attempts=1,
            incident_deadline_seconds=60,
            authorization_ttl_seconds=60,
        )
    )
    decision = policy.evaluate(
        wire,
        incident.observed_state,
        evaluated_at=proposal.timestamp,
        incident_started_at=proposal.timestamp,
    )
    assert decision.status == "APPROVED"
    assert decision.proposal_digest == fingerprint(proposal)
    executor = InMemoryExecutor(incident.observed_state)
    verifier = Mock()
    controller = RecoveryController(
        policy, verifier, executor, SQLiteJournal(tmp_path / "handoff.db")
    )
    window = examples.probe_window()
    result = controller.run(
        wire,
        incident.observed_state,
        (window,),
        window,
        evaluated_at=proposal.timestamp,
        clean_witness_mae_seconds=1.0,
        clean_throughput_rps=1 / 60,
        dry_run=True,
    )
    assert result.policy_decision == decision
    assert len(result.executions) == 1
    assert result.executions[0].status == "DRY_RUN"
    assert result.executions[0].mutation_state == "NOT_APPLIED"
    assert executor.state == incident.observed_state
    verifier.evaluate_sustained.assert_not_called()


def test_rejects_unknown_evidence():
    incident = examples.incident()
    reply = example_reply(incident)
    reply["evidence_ids"] = ["ev-" + "f" * 32]
    with pytest.raises(ValueError, match="unique evidence IDs"):
        make_agent("mock-gpt", reply).diagnose(incident)


def test_rejects_action_with_stale_identity():
    incident = examples.incident()
    diagnosis = make_agent("mock-gpt", example_reply(incident)).diagnose(incident)
    original = examples.proposal().action
    stale_action = original.model_copy(
        update={"expected_identity": original.desired_identity, "desired_identity": original.expected_identity}
    )
    with pytest.raises(ValueError, match="observed deployment and identity"):
        build_proposal(incident, diagnosis, stale_action)


def test_checks_artifact_digest_before_sending_evidence(monkeypatch):
    incident = examples.incident()
    artifact = b"Prediction drift increased at rollout."
    reference = incident.evidence[0].model_copy(
        update={"content_digest": f"sha256:{sha256(artifact).hexdigest()}"}
    )
    incident = incident.model_copy(update={"evidence": (reference,)})
    agent = make_agent("mock-gpt", example_reply(incident))
    complete = agent.provider._complete
    sent = []

    def record_prompt(instructions, prompt):
        sent.append(prompt)
        return complete(instructions, prompt)

    monkeypatch.setattr(agent.provider, "_complete", record_prompt)
    with pytest.raises(ValueError, match="public incident evidence reference"):
        agent.run(incident, diagnostic_artifacts={reference.evidence_id: b"wrong content"})
    assert not sent
    agent.run(incident, diagnostic_artifacts={reference.evidence_id: artifact})
    assert artifact.decode() in sent[0]
