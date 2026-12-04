
"""Live F1 model recovery integration test."""

import json
from pathlib import Path
from uuid import uuid4

from verimlops.adapters.kubernetes_state import (
    KubernetesState,
    utc_now,
)
from verimlops.adapters.kubernetes_executor import (
    KubernetesExecutor,
)
from verimlops.contracts.common import (
    EpisodeContext,
    StateIdentity,
)
from verimlops.contracts.actions import (
    ActionProposal,
    ExecutionRequest,
    RouteModel,
)
from verimlops.controller.policy import (
    PolicyController,
    load_policy_config,
)


def main():
    root = Path("load_testing/private/faults/F1")

    context = EpisodeContext(
        incident_id=f"f1-live-{uuid4()}",
        scenario_id="wrong-model",
        experiment_arm="TRACK_A",
        workload_seed=101,
    )

    state = KubernetesState()

    desired = StateIdentity(**json.loads(
        (root / "candidate_recovery_identity.json")
        .read_text()
    ))

    config = load_policy_config(
        root / "policy.integration.yaml"
    )

    policy = PolicyController(config)

    executor = KubernetesExecutor(
        state=state,
        policy_config=config,
        approved_models={
            desired.model_digest: "xgboost"
        },
    )

    checkpoint = state.snapshot(context)

    baseline_digest = (
        "sha256:"
        "58843ff55822aa9ec8a9ff021540aa671"
        "55a7903bbdd4c6e262c413b91e77551"
    )

    assert checkpoint.identity.model_digest == (
        baseline_digest
    ), "Expected baseline fault is not active"

    action_id = f"route-{uuid4()}"

    proposal = ActionProposal(
        schema_version="1.0.0",
        record_type="ActionProposal",
        record_id=f"proposal-{action_id}",
        context=context,
        timestamp=checkpoint.timestamp,
        source="member3-integration-test",
        synthetic=False,
        action_id=action_id,
        proposer_id="manual-integration-test",
        idempotency_key=action_id,
        attempt=1,
        action=RouteModel(
            action_type="ROUTE_TO_APPROVED_MODEL_REVISION",
            target=checkpoint.resource,
            expected_identity=checkpoint.identity,
            desired_identity=desired,
        ),
        evidence_ids=(checkpoint.record_id,),
        rationale=(
            "Restore the previously healthy "
            "XGBoost model revision."
        ),
    )

    decision = policy.evaluate(
        proposal,
        checkpoint,
        evaluated_at=utc_now(),
        incident_started_at=checkpoint.timestamp,
    )

    print("=== POLICY DECISION ===")
    print(decision.model_dump_json(indent=2))

    assert decision.status == "APPROVED"

    request = ExecutionRequest(
        schema_version="1.0.0",
        record_type="ExecutionRequest",
        record_id=f"request-{action_id}",
        context=context,
        timestamp=utc_now(),
        source="member3-integration-test",
        synthetic=False,
        proposal=proposal,
        authorization=decision,
        checkpoint=checkpoint,
        dry_run=False,
    )

    evidence = root / context.incident_id
    evidence.mkdir(parents=True, exist_ok=False)

    for name, record in {
        "checkpoint": checkpoint,
        "proposal": proposal,
        "policy_decision": decision,
        "execution_request": request,
    }.items():
        (evidence / f"{name}.json").write_text(
            record.model_dump_json(indent=2)
        )

    print("\n=== EXECUTING LIVE RECOVERY ===")

    result = executor.execute(request)

    (evidence / "execution_result.json").write_text(
        result.model_dump_json(indent=2)
    )

    print(result.model_dump_json(indent=2))

    assert result.status == "APPLIED"
    assert result.mutation_state == "APPLIED"
    assert result.after_snapshot is not None
    assert result.after_snapshot.identity == desired

    print("\nLIVE MODEL ROUTING: PASS")
    print("RECOVERY IDENTITY: PASS")
    print(f"Evidence saved: {evidence}")


if __name__ == "__main__":
    main()
