"""Frozen experiment scenario and complete episode record contracts."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from verimlops.contracts.actions import ActionExecutionRecord, ActionProposal, PolicyDecision
from verimlops.contracts.common import (
    Arm,
    Code,
    Digest,
    Identifier,
    Number,
    Record,
    ResourceRef,
    Timestamp,
)
from verimlops.contracts.incidents import RankedDiagnosis
from verimlops.contracts.outcomes import CompensationPlan, RecoveryOutcome, VerificationDecision
from verimlops.contracts.probes import DatasetManifest


class ExperimentScenario(Record):
    record_type: Literal["ExperimentScenario"]
    fault_family: Literal[
        "WRONG_MODEL",
        "FEATURE_MISMATCH",
        "DEPENDENCY_OUTAGE",
        "INFERENCE_LATENCY",
        "RESOURCE_PRESSURE",
        "TRAINING_CONFIGURATION",
        "BAD_MODEL_PROMOTION",
        "DEPLOYMENT_CONFIGURATION",
        "HEALTHY_CONTROL",
    ]
    severity: Literal["LOW", "HIGH", "NONE"]
    arm: Arm
    resource: ResourceRef
    dataset_manifest_digest: Digest
    model_digest: Digest
    configuration_digest: Digest
    deadline_seconds: Annotated[int, Field(gt=0)]

    @model_validator(mode="after")
    def arm_matches_context(self) -> Self:
        if self.arm != self.context.experiment_arm:
            raise ValueError("Scenario arm differs from context")
        return self


class CostRecord(Record):
    record_type: Literal["CostRecord"]
    model_id: Identifier
    input_tokens: Annotated[int, Field(ge=0)]
    output_tokens: Annotated[int, Field(ge=0)]
    tool_calls: Annotated[int, Field(ge=0)]
    cost_usd: Number


class FinalAudit(Record):
    record_type: Literal["FinalAudit"]
    partition_id: Identifier
    fault_manifest_digest: Digest
    status: Literal["PASS", "FAIL", "INCONCLUSIVE"]
    mae_seconds: Number | None
    reason_codes: Annotated[tuple[Code, ...], Field(min_length=1)]


class EpisodeResult(Record):
    record_type: Literal["EpisodeResult"]
    scenario: ExperimentScenario
    dataset: DatasetManifest
    fault_injected_at: Timestamp
    diagnosis: RankedDiagnosis | None
    proposals: tuple[ActionProposal, ...]
    policy_decisions: tuple[PolicyDecision, ...]
    executions: tuple[ActionExecutionRecord, ...]
    verifications: tuple[VerificationDecision, ...]
    compensations: tuple[CompensationPlan, ...]
    final_audit: FinalAudit | None
    outcome: RecoveryOutcome
    costs: tuple[CostRecord, ...]
    duration_seconds: Number

    @model_validator(mode="after")
    def final_audit_is_evaluator_only(self) -> Self:
        if self.final_audit and self.final_audit.source != "independent-evaluator":
            raise ValueError("Final audit must come from the independent evaluator")
        return self
