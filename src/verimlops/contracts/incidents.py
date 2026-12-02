"""Public diagnostic input and ranked diagnosis contracts."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from verimlops.contracts.actions import StateSnapshot
from verimlops.contracts.common import (
    Contract,
    Digest,
    Identifier,
    Probability,
    Record,
    ResourceRef,
    Text,
    Timestamp,
)


class EvidenceReference(Record):
    record_type: Literal["EvidenceReference"]
    evidence_id: Annotated[str, Field(pattern=r"^ev-[0-9a-f]{32}$")]
    kind: Literal["LOGS", "METRICS", "TRACES", "STATE"]
    visibility: Literal["diagnostic"]
    content_digest: Digest
    observed_at: Timestamp

    @model_validator(mode="after")
    def valid_time(self) -> Self:
        if self.observed_at > self.timestamp:
            raise ValueError("Evidence observation is in the future")
        return self


class IncidentBundle(Record):
    record_type: Literal["IncidentBundle"]
    resource: ResourceRef
    observed_state: StateSnapshot
    symptoms: Annotated[
        tuple[
            Literal["HIGH_ERROR_RATE", "HIGH_LATENCY", "PREDICTION_ANOMALY", "DEPENDENCY_ERROR"],
            ...,
        ],
        Field(min_length=1, max_length=4),
    ]
    evidence: Annotated[tuple[EvidenceReference, ...], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def coherent_incident(self) -> Self:
        if self.observed_state.resource != self.resource:
            raise ValueError("Observed state targets another resource")
        if len({item.evidence_id for item in self.evidence}) != len(self.evidence):
            raise ValueError("Duplicate incident evidence")
        if len(set(self.symptoms)) != len(self.symptoms):
            raise ValueError("Duplicate symptom")
        return self


class DiagnosisCandidate(Contract):
    rank: Annotated[int, Field(ge=1)]
    entity_kind: Literal["Service", "Deployment", "Pod", "Node"]
    entity_id: Identifier
    namespace: Identifier | None
    confidence: Probability | None
    explanation: Text

    @model_validator(mode="after")
    def node_has_no_namespace(self) -> Self:
        if (self.entity_kind == "Node") != (self.namespace is None):
            raise ValueError("Only Node diagnoses omit namespace")
        return self


class RankedDiagnosis(Record):
    record_type: Literal["RankedDiagnosis"]
    track: Literal["HISTORICAL_LOCALIZATION", "LIVE_REMEDIATION"]
    model_id: Identifier
    candidates: Annotated[tuple[DiagnosisCandidate, ...], Field(min_length=1, max_length=20)]
    evidence_ids: Annotated[tuple[Identifier, ...], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def valid_ranking(self) -> Self:
        if [item.rank for item in self.candidates] != list(range(1, len(self.candidates) + 1)):
            raise ValueError("Diagnosis ranks must be contiguous and ordered")
        entities = {(item.entity_kind, item.namespace, item.entity_id) for item in self.candidates}
        if len(entities) != len(self.candidates):
            raise ValueError("Duplicate diagnosis entity")
        historical = self.track == "HISTORICAL_LOCALIZATION"
        if historical != (self.context.experiment_arm == "TRACK_A"):
            raise ValueError("Historical localization must remain in TRACK_A")
        return self


def agent_payload(incident: IncidentBundle) -> str:
    """Serialize only the public incident type at the proposer trust boundary."""
    if type(incident) is not IncidentBundle:
        raise TypeError("Only IncidentBundle may enter the proposer boundary")
    return IncidentBundle.model_validate(incident).model_dump_json()
