"""Emit a synthetic ActionProposal for Member 1's controller tests."""

import json
from typing import Any

from verimlops.contracts import examples
from verimlops.contracts.incidents import IncidentBundle

from member4.diagnosis.multi_agent import compare
from member4.diagnosis.single_agent import SingleAgent
from member4.proposals.proposal_builder import build_proposal
from member4.providers.base import BaseLLMAdapter, ProviderReply


class MockProvider(BaseLLMAdapter):
    pricing_prefix = "MEMBER4_MOCK"

    def __init__(self, model: str, reply: str):
        self.model = model
        self.reply = reply

    def _complete(self, instructions: str, prompt: str) -> ProviderReply:
        return ProviderReply(self.model, self.reply, 0, 0)


def example_reply(incident: IncidentBundle) -> dict[str, Any]:
    return {
        "candidates": [
            {
                "rank": 1,
                "entity_kind": "Deployment",
                "entity_id": incident.resource.name,
                "namespace": incident.resource.namespace,
                "confidence": 0.8,
                "explanation": "Synthetic example ranks the deployment for a model revision change.",
            }
        ],
        "evidence_ids": [item.evidence_id for item in incident.evidence],
    }


def main() -> None:
    incident = examples.incident()
    reply = json.dumps(example_reply(incident))
    agents = tuple(
        SingleAgent(MockProvider(name, reply), name, clock=lambda: examples.NOW)
        for name in ("mock-gpt", "mock-claude")
    )
    diagnosis, _ = compare(incident, agents)
    proposal = build_proposal(incident, diagnosis, examples.proposal().action)
    print(proposal.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
