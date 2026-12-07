"""Bounded prompt construction with no hidden truth or evaluator data."""

from verimlops.contracts.incidents import IncidentBundle, agent_payload

SYSTEM_INSTRUCTIONS = """You are a diagnostic proposer, not an executor.
Return exactly one JSON object and no Markdown. Do not invent evidence IDs.
Rank likely faulty entities and recommend exactly one action from the supplied
closed vocabulary. Never emit shell commands, kubectl commands, secrets, hidden
fault truth, policy decisions, verification results, or final audit data."""

OUTPUT_SHAPE = """{
  "candidates": [{
    "entity_kind": "Service|Deployment|Pod|Node",
    "entity_id": "identifier",
    "namespace": "identifier or null",
    "confidence": 0.0,
    "explanation": "evidence-grounded explanation"
  }],
  "evidence_ids": ["an ID present in the incident"],
  "recommended_action": "one action from the supplied closed vocabulary",
  "rationale": "short evidence-grounded rationale"
}"""


def build_prompt(incident: IncidentBundle) -> str:
    return (
        f"{SYSTEM_INSTRUCTIONS}\n\n"
        f"Required output schema:\n{OUTPUT_SHAPE}\n\n"
        f"Public incident JSON:\n{agent_payload(incident)}"
    )
