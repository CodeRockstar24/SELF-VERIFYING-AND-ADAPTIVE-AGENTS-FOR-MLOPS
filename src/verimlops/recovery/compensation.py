"""Create a typed rollback to a pre-action checkpoint."""

from datetime import datetime

from verimlops.contracts.actions import ActionProposal, RollbackDeployment, StateSnapshot
from verimlops.contracts.outcomes import CompensationPlan


def build_compensation(
    failed: ActionProposal,
    current: StateSnapshot,
    known_good: StateSnapshot,
    *,
    created_at: datetime,
    policy_version: str,
) -> tuple[CompensationPlan, ActionProposal]:
    action = RollbackDeployment(
        action_type="ROLLBACK_APPROVED_DEPLOYMENT",
        target=current.resource,
        expected_identity=current.identity,
        desired_identity=known_good.identity,
    )
    proposal = ActionProposal(
        schema_version="1.0.0",
        record_type="ActionProposal",
        record_id=f"compensation-proposal-{failed.action_id}",
        context=failed.context,
        timestamp=created_at,
        source="independent-recovery-controller",
        synthetic=failed.synthetic,
        action_id=f"compensate-{failed.action_id}",
        proposer_id="deterministic-compensation-v1",
        idempotency_key=f"compensate:{failed.idempotency_key}",
        attempt=1,
        action=action,
        evidence_ids=failed.evidence_ids,
        rationale="Restore the reviewed pre-action checkpoint after failed verification.",
    )
    plan = CompensationPlan(
        schema_version="1.0.0",
        record_type="CompensationPlan",
        record_id=f"compensation-plan-{failed.action_id}",
        context=failed.context,
        timestamp=created_at,
        source="independent-recovery-controller",
        synthetic=failed.synthetic,
        failed_action_id=failed.action_id,
        checkpoint_id=known_good.record_id,
        known_good_snapshot=known_good,
        action=action,
        policy_version=policy_version,
        maximum_attempts=1,
    )
    return plan, proposal
