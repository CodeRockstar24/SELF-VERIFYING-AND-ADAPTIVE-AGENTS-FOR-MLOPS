"""Typed remediation actions and authorization/execution envelopes."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from verimlops.contracts.common import (
    Code,
    Contract,
    Digest,
    Identifier,
    PositiveCount,
    Record,
    ResourceRef,
    StateIdentity,
    Text,
    Timestamp,
    fingerprint,
)

ACTION_TYPES = (
    "ROUTE_TO_APPROVED_MODEL_REVISION",
    "RESTORE_APPROVED_CONFIGURATION",
    "ROLLBACK_APPROVED_DEPLOYMENT",
    "RESTART_APPROVED_WORKLOAD",
)


class StateSnapshot(Record):
    record_type: Literal["StateSnapshot"]
    resource: ResourceRef
    identity: StateIdentity
    resource_version: Identifier
    generation: PositiveCount
    observed_generation: Annotated[int, Field(ge=0)]
    desired_replicas: Annotated[int, Field(ge=0)]
    ready_replicas: Annotated[int, Field(ge=0)]

    @model_validator(mode="after")
    def valid_generation(self) -> Self:
        if self.observed_generation > self.generation:
            raise ValueError("Observed generation cannot exceed generation")
        return self


class ActionBase(Contract):
    target: ResourceRef
    expected_identity: StateIdentity


class RouteModel(ActionBase):
    action_type: Literal["ROUTE_TO_APPROVED_MODEL_REVISION"]
    desired_identity: StateIdentity

    @model_validator(mode="after")
    def only_model_changes(self) -> Self:
        unchanged = ("image_digest", "feature_schema_digest", "configuration_digest")
        if any(
            getattr(self.expected_identity, key) != getattr(self.desired_identity, key)
            for key in unchanged
        ):
            raise ValueError("Route-model action may only change the model digest")
        if self.expected_identity == self.desired_identity:
            raise ValueError("Route-model action must change the model")
        return self


class RestoreConfiguration(ActionBase):
    action_type: Literal["RESTORE_APPROVED_CONFIGURATION"]
    desired_identity: StateIdentity

    @model_validator(mode="after")
    def restricted_change(self) -> Self:
        for key in ("image_digest", "model_digest"):
            if getattr(self.expected_identity, key) != getattr(self.desired_identity, key):
                raise ValueError("Configuration action cannot change image or model")
        if self.expected_identity == self.desired_identity:
            raise ValueError("Configuration action must change configuration or feature schema")
        return self


class RollbackDeployment(ActionBase):
    action_type: Literal["ROLLBACK_APPROVED_DEPLOYMENT"]
    desired_identity: StateIdentity

    @model_validator(mode="after")
    def different_identity(self) -> Self:
        if self.expected_identity == self.desired_identity:
            raise ValueError("Rollback must name a different identity")
        return self


class RestartWorkload(ActionBase):
    action_type: Literal["RESTART_APPROVED_WORKLOAD"]


Action = Annotated[
    RouteModel | RestoreConfiguration | RollbackDeployment | RestartWorkload,
    Field(discriminator="action_type"),
]


def desired_identity(action: Action) -> StateIdentity:
    if isinstance(action, RestartWorkload):
        return action.expected_identity
    return action.desired_identity


class ActionProposal(Record):
    record_type: Literal["ActionProposal"]
    action_id: Identifier
    proposer_id: Identifier
    idempotency_key: Identifier
    attempt: Annotated[int, Field(ge=1, le=100)]
    action: Action
    evidence_ids: Annotated[tuple[Identifier, ...], Field(min_length=1, max_length=100)]
    rationale: Text

    @model_validator(mode="after")
    def unique_evidence(self) -> Self:
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("Duplicate proposal evidence")
        return self


class PolicyDecision(Record):
    record_type: Literal["PolicyDecision"]
    action_id: Identifier
    proposal_digest: Digest
    policy_version: Identifier
    status: Literal["APPROVED", "REJECTED"]
    reason_codes: Annotated[tuple[Code, ...], Field(min_length=1)]
    checkpoint_id: Identifier | None
    expires_at: Timestamp

    @model_validator(mode="after")
    def approval_requires_checkpoint(self) -> Self:
        if self.expires_at <= self.timestamp:
            raise ValueError("Authorization must expire after issue time")
        if self.status == "APPROVED" and self.checkpoint_id is None:
            raise ValueError("Approved action requires a checkpoint")
        return self


class ExecutionRequest(Record):
    record_type: Literal["ExecutionRequest"]
    proposal: ActionProposal
    authorization: PolicyDecision
    checkpoint: StateSnapshot
    dry_run: bool

    @model_validator(mode="after")
    def bound_authorization(self) -> Self:
        proposal = self.proposal
        decision = self.authorization
        if decision.status != "APPROVED":
            raise ValueError("Execution requires approval")
        if decision.action_id != proposal.action_id or decision.proposal_digest != fingerprint(
            proposal
        ):
            raise ValueError("Authorization is not bound to this exact proposal")
        if decision.checkpoint_id != self.checkpoint.record_id:
            raise ValueError("Wrong authorization checkpoint")
        if self.checkpoint.resource != proposal.action.target:
            raise ValueError("Checkpoint targets another resource")
        if self.checkpoint.identity != proposal.action.expected_identity:
            raise ValueError("Expected state differs from checkpoint")
        if self.timestamp >= decision.expires_at:
            raise ValueError("Authorization expired")
        return self


class PreflightReport(Record):
    record_type: Literal["PreflightReport"]
    action_id: Identifier
    status: Literal["READY", "CONFLICT", "REJECTED"]
    reason_codes: Annotated[tuple[Code, ...], Field(min_length=1)]


class ActionExecutionRecord(Record):
    record_type: Literal["ActionExecutionRecord"]
    action_id: Identifier
    proposal_id: Identifier
    idempotency_key: Identifier
    request_digest: Digest
    started_at: Timestamp
    finished_at: Timestamp
    status: Literal["APPLIED", "DRY_RUN", "FAILED", "TIMED_OUT", "CONFLICT"]
    mutation_state: Literal["NOT_APPLIED", "APPLIED", "UNKNOWN"]
    before_snapshot_id: Identifier
    after_snapshot: StateSnapshot | None
    reason_codes: Annotated[tuple[Code, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def coherent_result(self) -> Self:
        if not self.started_at <= self.finished_at <= self.timestamp:
            raise ValueError("Execution timestamps are out of order")
        if self.status == "APPLIED" and (
            self.mutation_state != "APPLIED" or self.after_snapshot is None
        ):
            raise ValueError("Applied result requires observed state")
        if self.status in ("DRY_RUN", "CONFLICT") and self.mutation_state != "NOT_APPLIED":
            raise ValueError("Dry run/conflict cannot claim mutation")
        if self.status == "TIMED_OUT" and self.mutation_state == "NOT_APPLIED":
            raise ValueError("Timeout cannot establish that no mutation occurred")
        return self
