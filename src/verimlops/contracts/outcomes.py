"""Verification, compensation, and recovery outcome contracts."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from verimlops.contracts.actions import Action, StateSnapshot, desired_identity
from verimlops.contracts.common import Code, Contract, Identifier, Number, Record

Decision = Literal["PASS", "FAIL", "INCONCLUSIVE"]


class GateResult(Contract):
    gate: Literal["FRESHNESS", "STATE", "WORKLOAD", "ERRORS", "LATENCY", "THROUGHPUT", "QUALITY"]
    status: Decision
    reason_codes: Annotated[tuple[Code, ...], Field(min_length=1)]


class VerificationMeasurements(Contract):
    offered_requests: Annotated[int, Field(ge=0)]
    observed_requests: Annotated[int, Field(ge=0)]
    distinct_witness_examples: Annotated[int, Field(ge=0)]
    error_rate: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] | None
    p95_latency_ms: Number | None
    successful_throughput_rps: Number | None
    witness_mae_seconds: Number | None
    clean_witness_mae_seconds: Number | None


class VerificationDecision(Record):
    record_type: Literal["VerificationDecision"]
    status: Decision
    stage: Literal["WINDOW", "SOAK", "SUSTAINED", "COMPENSATION"]
    policy_version: Identifier
    window_ids: Annotated[tuple[Identifier, ...], Field(min_length=1)]
    gates: Annotated[tuple[GateResult, ...], Field(min_length=1)]
    measurements: VerificationMeasurements
    reason_codes: Annotated[tuple[Code, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def decision_matches_gates(self) -> Self:
        statuses = {item.status for item in self.gates}
        if self.status == "PASS" and statuses != {"PASS"}:
            raise ValueError("PASS requires every gate to pass")
        if self.status == "FAIL" and "FAIL" not in statuses:
            raise ValueError("FAIL requires a failed gate")
        if self.status == "INCONCLUSIVE" and "INCONCLUSIVE" not in statuses:
            raise ValueError("INCONCLUSIVE requires an inconclusive gate")
        if self.measurements.observed_requests > self.measurements.offered_requests:
            raise ValueError("Observed requests exceed offered requests")
        return self


class CompensationPlan(Record):
    record_type: Literal["CompensationPlan"]
    failed_action_id: Identifier
    checkpoint_id: Identifier
    known_good_snapshot: StateSnapshot
    action: Action
    policy_version: Identifier
    maximum_attempts: Annotated[int, Field(ge=1, le=2)]

    @model_validator(mode="after")
    def valid_fallback(self) -> Self:
        if self.action.target != self.known_good_snapshot.resource:
            raise ValueError("Fallback resource mismatch")
        if desired_identity(self.action) != self.known_good_snapshot.identity:
            raise ValueError("Compensation must target known-good identity")
        return self


class RecoveryOutcome(Record):
    record_type: Literal["RecoveryOutcome"]
    status: Literal[
        "VERIFIED_RECOVERY",
        "VERIFIED_FALLBACK",
        "RESTORED_CONFIGURATION",
        "UNVERIFIED_RESTORATION",
        "REJECTED_BY_POLICY",
        "CONFLICT",
        "UNRESOLVED",
        "ESCALATED",
    ]
    configuration_restored: bool | None
    service_verified: bool
    verification: VerificationDecision | None
    reason_codes: Annotated[tuple[Code, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def valid_claim(self) -> Self:
        claimed = self.status in {"VERIFIED_RECOVERY", "VERIFIED_FALLBACK"}
        if self.service_verified != claimed:
            raise ValueError("Restoration and verified recovery are distinct")
        if claimed and (
            self.verification is None
            or self.verification.status != "PASS"
            or self.verification.stage not in {"SUSTAINED", "COMPENSATION"}
        ):
            raise ValueError("Verified recovery requires sustained PASS")
        return self
