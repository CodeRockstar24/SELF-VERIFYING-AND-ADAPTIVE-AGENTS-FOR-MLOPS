"""Strict internal model for untrusted provider output."""

import json
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from verimlops.contracts.common import Identifier, Probability, Text

AgentAction = Literal[
    "ROUTE_TO_APPROVED_MODEL_REVISION",
    "RESTORE_APPROVED_CONFIGURATION",
    "ROLLBACK_APPROVED_DEPLOYMENT",
    "RESTART_APPROVED_WORKLOAD",
]


class AgentCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    entity_kind: Literal["Service", "Deployment", "Pod", "Node"]
    entity_id: Identifier
    namespace: Identifier | None
    confidence: Probability | None
    explanation: Text

    @model_validator(mode="after")
    def node_has_no_namespace(self) -> Self:
        if (self.entity_kind == "Node") != (self.namespace is None):
            raise ValueError("Only Node candidates omit namespace")
        return self


class AgentDecision(BaseModel):
    """The only JSON shape accepted from an LLM provider."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    candidates: Annotated[tuple[AgentCandidate, ...], Field(min_length=1, max_length=20)]
    evidence_ids: Annotated[tuple[Identifier, ...], Field(min_length=1, max_length=100)]
    recommended_action: AgentAction
    rationale: Text

    @model_validator(mode="after")
    def unique_values(self) -> Self:
        entities = {(item.entity_kind, item.namespace, item.entity_id) for item in self.candidates}
        if len(entities) != len(self.candidates):
            raise ValueError("Duplicate diagnosis candidate")
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("Duplicate evidence ID")
        return self


def parse_decision(payload: str, *, maximum_bytes: int = 128 * 1024) -> AgentDecision:
    """Parse strict JSON, rejecting wrappers, duplicate keys, and oversized output."""

    raw = payload.encode("utf-8")
    if len(raw) > maximum_bytes:
        raise ValueError("Provider output exceeds the configured limit")

    def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON object key")
            result[key] = value
        return result

    json.loads(payload, object_pairs_hook=unique_object)
    return AgentDecision.model_validate_json(payload)
