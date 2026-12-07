"""Exercise policy, restricted execution and independent fallback on local k3d."""

import argparse
import copy
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from verimlops.adapters.kubernetes_state import configuration_digest, get_deployment
from verimlops.adapters.verified_live_probes import StabilizingProbeState, VerifiedLiveProbeSource
from verimlops.contracts.actions import ActionProposal, RestoreConfiguration, StateSnapshot
from verimlops.contracts.common import decode, fingerprint
from verimlops.controller.live_workflow import LiveRecoveryWorkflow, save_json
from verimlops.controller.policy import PolicyController

PRIVATE = Path("load_testing/private")
BASELINE = PRIVATE / "full-benchmark-v1"
URL = "http://127.0.0.1:18000"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    if (PRIVATE / "faults/active_fault.json").exists():
        raise RuntimeError("Reset the existing experiment before running the rollback trial")
    baseline = json.loads((BASELINE / "baseline/baseline_report.json").read_text(encoding="utf-8"))
    verified = json.loads((BASELINE / "clean_verification.json").read_text(encoding="utf-8"))
    if verified["status"] != "PASS":
        raise RuntimeError("A verified clean baseline is required")
    healthy = decode(StateSnapshot, (BASELINE / "healthy_snapshot.json").read_bytes())

    workflow = LiveRecoveryWorkflow(private_root=PRIVATE, base_url=URL)
    workflow.probes = VerifiedLiveProbeSource(
        state=StabilizingProbeState(base_url=URL), base_url=URL,
        workload_path=PRIVATE / "witness_seed101.json",
        config_path=BASELINE / "verification.frozen.yaml",
    )
    trial_id = uuid4().hex[:16]
    context = healthy.context.model_copy(update={
        "scenario_id": f"rollback-{trial_id}", "incident_id": f"rollback-{trial_id}",
    })
    current = workflow.state.snapshot(context)
    stable_digest = fingerprint(current.identity)
    if (
        current.identity != healthy.identity
        or stable_digest not in workflow.executor.approved_specs
    ):
        raise RuntimeError("Rollback trial requires the frozen, approved baseline identity")

    # Introduce a candidate that passes static authorization but fails the live latency gate.
    # This allowance is process-local and applies only to this controlled k3d experiment.
    spec = copy.deepcopy(get_deployment()["spec"])
    env = spec["template"]["spec"]["containers"][0]["env"]
    if any(item["name"] == "INFERENCE_DELAY_MS" for item in env):
        raise RuntimeError("The candidate requires the clean deployment without the delay setting")
    env.append({"name": "INFERENCE_DELAY_MS", "value": "750"})
    candidate = current.identity.model_copy(update={
        "configuration_digest": configuration_digest({"spec": spec}),
    })
    candidate_digest = fingerprint(candidate)
    policy = workflow.policy.config
    trial_policy = policy.model_copy(update={
        "policy_version": "local-rollback-trial",
        "approved_configuration_digests": [*policy.approved_configuration_digests,
                                           candidate.configuration_digest],
        "known_good_identity_digests": [*policy.known_good_identity_digests, candidate_digest],
    })
    workflow.policy = PolicyController(trial_policy)
    workflow.executor.policy = trial_policy
    workflow.executor.approved_specs[candidate_digest] = spec
    start = datetime.now(UTC)
    proposal = ActionProposal(
        schema_version="1.0.0", record_type="ActionProposal",
        record_id=f"proposal-{trial_id}", context=context, timestamp=start,
        source="controlled-local-experiment", synthetic=False,
        action_id=f"action-{trial_id}", proposer_id="controlled-local-experiment",
        idempotency_key=f"rollback-{trial_id}", attempt=1,
        action=RestoreConfiguration(
            action_type="RESTORE_APPROVED_CONFIGURATION", target=current.resource,
            expected_identity=current.identity, desired_identity=candidate,
        ),
        evidence_ids=("rollback-trial-protocol",),
        rationale="Apply the bounded experimental candidate to test automatic compensation.",
    )
    cleanup = False
    try:
        print("Starting approved candidate and independent verification.", flush=True)
        result = workflow.run(
            proposal, incident_started_at=start, dry_run=False,
            clean_witness_mae_seconds=baseline["summary"]["mae_seconds"],
            clean_throughput_rps=baseline["summary"]["successful_throughput_rps"],
        )
        folder = PRIVATE / "live_workflows" / result["run_id"]
        evidence = {}
        for phase, prefix in (("primary", folder), ("fallback", folder / "fallback")):
            decision = prefix / "verification/independent_verification.json"
            report = prefix / "verification/verification_report.json"
            record = prefix / "execution_result.json"
            if decision.is_file() and report.is_file() and record.is_file():
                verification = json.loads(decision.read_text(encoding="utf-8"))
                measured = json.loads(report.read_text(encoding="utf-8"))
                applied = json.loads(record.read_text(encoding="utf-8"))
                evidence[phase] = {
                    "execution_status": applied["status"],
                    "verification_status": verification["status"],
                    "gates": verification["gates"],
                    "windows": measured["windows"],
                }
        result["experiment"] = "CONTROLLED_LOCAL_ROLLBACK"
        result["llm_used"] = False
        result["evidence"] = evidence
        save_json(args.output / "rollback_result.json", result)
        healthy_again = workflow.state.snapshot(context).identity == current.identity
        print(result["status"], result["reason_codes"], flush=True)
        return 0 if result["status"] == "VERIFIED_FALLBACK" and healthy_again else 1
    finally:
        try:
            deployed = get_deployment()
            candidate_active = configuration_digest(deployed) == candidate.configuration_digest
            if candidate_active:
                os.environ.pop("VERIMLOPS_EXECUTOR_KUBECONFIG", None)
                kubectl = ["kubectl", "--context", "k3d-verimlops", "-n", "verimlops-research"]
                subprocess.run([*kubectl, "set", "env", "deployment/taxi-inference",
                                "INFERENCE_DELAY_MS-"], check=True)
                subprocess.run([*kubectl, "rollout", "status", "deployment/taxi-inference",
                                "--timeout=75s"], check=True)
                cleanup = True
        finally:
            save_json(args.output / "cleanup.json", {"manual_cleanup": cleanup})


if __name__ == "__main__":
    raise SystemExit(main())
