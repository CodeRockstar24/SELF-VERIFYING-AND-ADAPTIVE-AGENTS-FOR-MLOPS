"""Deterministic allowlist policy independent of any proposing model."""

from datetime import datetime, timedelta
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from verimlops.contracts.actions import (
    ActionProposal,
    PolicyDecision,
    RestartWorkload,
    StateSnapshot,
    desired_identity,
)
from verimlops.contracts.common import fingerprint


class PolicyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    policy_version: str
    allowed_namespaces: list[str]
    allowed_resources: list[str]
    approved_image_digests: list[str]
    approved_model_digests: list[str]
    approved_feature_schema_digests: list[str]
    approved_configuration_digests: list[str]
    known_good_identity_digests: list[str]
    allow_restart: bool
    maximum_attempts: int = Field(ge=1, le=10)
    incident_deadline_seconds: int = Field(gt=0)
    authorization_ttl_seconds: int = Field(gt=0, le=300)


def load_policy_config(path: str | Path) -> PolicyConfig:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Policy configuration must be a YAML object")
    return PolicyConfig.model_validate(raw)


class PolicyController:
    def __init__(self, config: PolicyConfig) -> None:
        self.config = config

    def evaluate(
        self,
        proposal: ActionProposal,
        checkpoint: StateSnapshot,
        *,
        evaluated_at: datetime,
        incident_started_at: datetime,
    ) -> PolicyDecision:
        reasons: list[str] = []
        action = proposal.action
        resource_key = f"{action.target.kind}/{action.target.name}"
        desired = desired_identity(action)
        if action.target.namespace not in self.config.allowed_namespaces:
            reasons.append("NAMESPACE_NOT_ALLOWED")
        if resource_key not in self.config.allowed_resources:
            reasons.append("RESOURCE_NOT_ALLOWED")
        if proposal.attempt > self.config.maximum_attempts:
            reasons.append("RETRY_BUDGET_EXCEEDED")
        if (
            evaluated_at - incident_started_at
        ).total_seconds() > self.config.incident_deadline_seconds:
            reasons.append("INCIDENT_DEADLINE_EXPIRED")
        if checkpoint.resource != action.target or checkpoint.identity != action.expected_identity:
            reasons.append("EXPECTED_STATE_CONFLICT")
        if desired.image_digest not in self.config.approved_image_digests:
            reasons.append("IMAGE_NOT_APPROVED")
        if desired.model_digest not in self.config.approved_model_digests:
            reasons.append("MODEL_NOT_APPROVED")
        if desired.feature_schema_digest not in self.config.approved_feature_schema_digests:
            reasons.append("FEATURE_SCHEMA_NOT_APPROVED")
        if desired.configuration_digest not in self.config.approved_configuration_digests:
            reasons.append("CONFIGURATION_NOT_APPROVED")
        if isinstance(action, RestartWorkload) and not self.config.allow_restart:
            reasons.append("RESTART_NOT_ALLOWED")
        approved = not reasons
        return PolicyDecision(
            schema_version="1.0.0",
            record_type="PolicyDecision",
            record_id=f"policy-{proposal.action_id}-{proposal.attempt}",
            context=proposal.context,
            timestamp=evaluated_at,
            source="independent-policy-controller",
            synthetic=proposal.synthetic,
            action_id=proposal.action_id,
            proposal_digest=fingerprint(proposal),
            policy_version=self.config.policy_version,
            status="APPROVED" if approved else "REJECTED",
            reason_codes=("POLICY_APPROVED",) if approved else tuple(reasons),
            checkpoint_id=checkpoint.record_id if approved else None,
            expires_at=evaluated_at + timedelta(seconds=self.config.authorization_ttl_seconds),
        )
