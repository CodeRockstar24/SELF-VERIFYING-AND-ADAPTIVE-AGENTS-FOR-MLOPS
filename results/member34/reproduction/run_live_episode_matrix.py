"""Run matched diagnosis and independent recovery on the local k3d taxi service."""

import argparse
import csv
import json
import os
import subprocess
import sys
from pathlib import Path
from time import monotonic
from uuid import uuid4

import httpx
from export_local_results import make_episode
from member4.diagnosis.single_agent import DiagnosisReply, ranked_diagnosis
from member4.evidence.collector import (
    collect_incident,
    create_evidence,
    encode_artifact,
    save_incident,
)
from member4.proposals.proposal_builder import build_proposal
from run_three_fault_pilot import (
    base_url,
    baseline_root,
    cmd,
    fault_marker,
    now,
    private,
    public_summary,
    read_json,
    save_record,
    stable_state,
    write_json,
)

from verimlops.adapters.kubernetes_state import kubectl
from verimlops.adapters.live_probes import LiveProbeSource
from verimlops.adapters.verified_live_probes import StabilizingProbeState, VerifiedLiveProbeSource
from verimlops.contracts.actions import RestoreConfiguration, RouteModel, StateSnapshot
from verimlops.contracts.common import decode
from verimlops.contracts.incidents import DiagnosisCandidate
from verimlops.controller.live_workflow import LiveRecoveryWorkflow

ARMS = {"B1": "openai", "B2": "gemini", "B3": "claude", "B4": "llama", "A3": "ensemble"}
CASES = {
    "WRONG_MODEL": ("F1", "HIGH", "baseline", "taxi-inference"),
    "INFERENCE_LATENCY": ("F4", "LOW", "xgboost", "taxi-inference"),
    "DEPENDENCY_OUTAGE": ("F3", "LOW", "xgboost", "taxi-features"),
}
ALIASES = {"component-a": "taxi-api", "component-b": "taxi-features",
           "component-c": "taxi-inference"}
NAMESPACE = "verimlops-research"
HOSTED_WORKER = Path(__file__).with_name("diagnose_live_projection.py")
MANIFEST = Path("ml_pipeline/manifests/dataset_partitions_2025.json")


def ready(resource):
    result = kubectl("get", "deployment", resource, "-o",
                     "jsonpath={.status.readyReplicas}").strip()
    return int(result or "0") > 0


def public_projection(clean, measured, healthy, faulty, settings):
    """Only fixed categories leave this process. No measured numbers or original IDs."""
    return {
        "model_changed": healthy.identity.model_digest != faulty.identity.model_digest,
        "settings_changed": (
            healthy.identity.configuration_digest != faulty.identity.configuration_digest
        ),
        "prediction_error_high": (
            measured["mae_seconds"] is not None
            and measured["mae_seconds"] > clean["mae_seconds"] * 1.1
        ),
        "latency_high": measured["p95_latency_ms"] > settings.maximum_p95_latency_ms,
        "request_failures_high": measured["error_rate"] > settings.maximum_error_rate,
        "features_ready": ready("taxi-features"),
        "inference_ready": ready("taxi-inference"),
    }


def query_hosted(projection, arm, env_file):
    # The child receives seven booleans, a provider selector and the key-file path.
    # It receives neither the IncidentBundle nor executor credentials.
    runner_env = dict(os.environ)
    for key in tuple(runner_env):
        if "KUBECONFIG" in key.upper():
            runner_env.pop(key)
    run = subprocess.run(
        [sys.executable, str(HOSTED_WORKER), "--arm", ARMS[arm], "--env", str(env_file)],
        input=json.dumps(projection), capture_output=True, text=True, timeout=155,
        env=runner_env, check=False,
    )
    if run.returncode:
        raise RuntimeError(f"Hosted projection worker exited with code {run.returncode}")
    return json.loads(run.stdout)


def bind_result(incident, public_result, local_ref):
    """Map provider aliases back to local evidence without trusting model-supplied targets."""
    raw_candidates = public_result["diagnosis"]["candidates"]
    top = raw_candidates[0]
    if (top["namespace"] != "example-study" or top["entity_kind"] != "Deployment"
            or top["entity_id"] not in ALIASES):
        raise ValueError("The top diagnosis is outside the experiment resource catalog")
    candidates = []
    for item in raw_candidates:
        if (item["namespace"] != "example-study" or item["entity_kind"] != "Deployment"
                or item["entity_id"] not in ALIASES):
            continue
        candidates.append(DiagnosisCandidate(
            rank=len(candidates) + 1, entity_kind="Deployment",
            entity_id=ALIASES[item["entity_id"]], namespace=NAMESPACE,
            confidence=item["confidence"],
            explanation="Ranked using the measured categorical incident evidence.",
        ))
    if not candidates:
        raise ValueError("Hosted diagnosis did not identify any known component")
    return ranked_diagnosis(
        incident, public_result["diagnosis"]["model_id"],
        DiagnosisReply(candidates=tuple(candidates), evidence_ids=(local_ref.evidence_id,)), now(),
    )


def eligible_action(incident, healthy):
    current = incident.observed_state.identity
    desired = healthy.identity
    if (current.image_digest != desired.image_digest
            or current.feature_schema_digest != desired.feature_schema_digest):
        return None
    if current.model_digest != desired.model_digest:
        if current.configuration_digest != desired.configuration_digest:
            return None
        return RouteModel(
            action_type="ROUTE_TO_APPROVED_MODEL_REVISION", target=incident.resource,
            expected_identity=current, desired_identity=desired,
        )
    if current.configuration_digest != desired.configuration_digest:
        return RestoreConfiguration(
            action_type="RESTORE_APPROVED_CONFIGURATION", target=incident.resource,
            expected_identity=current, desired_identity=desired,
        )
    return None


def rank_metrics(hosted, expected):
    result = hosted.get("diagnosis") or hosted.get("source_diagnosis")
    if result is None:
        return {"recall_at_1": 0, "recall_at_3": 0, "mrr": 0.0}
    rank = next((c["rank"] for c in result["candidates"] if (
        c["entity_kind"] == "Deployment" and c["namespace"] == "example-study"
        and ALIASES.get(c["entity_id"]) == expected
    )), None)
    return {"recall_at_1": int(rank == 1), "recall_at_3": int(rank is not None and rank <= 3),
            "mrr": 1 / rank if rank else 0.0}


def clean_start(state, context, healthy):
    if fault_marker.exists():
        raise RuntimeError("Another fault is still active")
    if stable_state(state, context, "xgboost").identity != healthy.identity:
        raise RuntimeError("The deployment does not match the frozen clean identity")
    if httpx.get(f"{base_url}/health/ready", timeout=8).status_code != 200:
        raise RuntimeError("The clean service is not ready")


def recover(incident, diagnosis, healthy, started, clean, directory):
    action = eligible_action(incident, healthy)
    if action is None or diagnosis.candidates[0].entity_id != incident.resource.name:
        return {"status": "ESCALATED", "policy_status": "NOT_SUBMITTED",
                "reason": "NO_APPROVED_REPAIR_FOR_OBSERVED_STATE_OR_RANKED_COMPONENT"}
    proposal = build_proposal(incident, diagnosis, action)
    save_record(directory / "proposal.json", proposal)
    workflow = LiveRecoveryWorkflow(private_root=private, base_url=base_url)
    workflow.probes = VerifiedLiveProbeSource(
        state=StabilizingProbeState(base_url=base_url), base_url=base_url,
        workload_path=private / "witness_seed101.json",
        config_path=baseline_root / "verification.frozen.yaml",
    )
    outcome = workflow.run(
        proposal, incident_started_at=started, dry_run=False,
        clean_witness_mae_seconds=clean["mae_seconds"],
        clean_throughput_rps=clean["successful_throughput_rps"],
    )
    result = {"status": outcome["status"], "workflow": outcome,
              "proposal": proposal.model_dump(mode="json"), "proposal_schema_valid": True}
    folder = private / "live_workflows" / outcome["run_id"]
    for key, relative in (
        ("policy_decision", "policy_decision.json"), ("execution", "execution_result.json"),
        ("verification", "verification/verification_report.json"),
        ("independent_verification", "verification/independent_verification.json"),
        ("fallback_plan", "fallback/plan.json"),
        ("fallback_proposal", "fallback/proposal.json"),
        ("fallback_policy", "fallback/policy_decision.json"),
        ("fallback_execution", "fallback/execution_result.json"),
        ("fallback_verification", "fallback/verification/independent_verification.json"),
    ):
        if (folder / relative).is_file():
            result[key] = read_json(folder / relative)
    return result


def run_episode(family, arm, env_file, directory):
    fault_code, severity, faulty_model, expected = CASES[family]
    os.environ.pop("VERIMLOPS_EXECUTOR_KUBECONFIG", None)
    healthy = decode(StateSnapshot, (baseline_root / "healthy_snapshot.json").read_bytes())
    if read_json(baseline_root / "clean_verification.json")["status"] != "PASS":
        raise RuntimeError("The frozen baseline did not pass")
    clean = read_json(baseline_root / "baseline/baseline_report.json")["summary"]
    opaque_id = uuid4().hex[:16]
    context = healthy.context.model_copy(update={
        "experiment_arm": arm, "scenario_id": f"matched-{opaque_id}",
        "incident_id": f"live-{opaque_id}",
    })
    state = StabilizingProbeState(base_url=base_url)
    clean_start(state, context, healthy)
    probe = LiveProbeSource(
        state=state, base_url=base_url, workload_path=private / "witness_seed101.json",
        config_path=baseline_root / "verification.frozen.yaml",
    )
    directory.mkdir(parents=True)
    started, wall = now(), monotonic()
    report = {
        "fault": family, "arm": arm, "provider": ARMS[arm], "status": "STARTED",
        "incident_started_at": started.isoformat(), "incident_id": context.incident_id,
        "mode": "LIVE", "baseline_identity_confirmed": True,
    }
    report_path = directory / "episode_run.json"
    write_json(report_path, report)
    print(f"Starting {family} {arm}", flush=True)
    try:
        cmd(sys.executable, "fault_injection/manage_faults.py", "inject",
            "--fault", fault_code, "--severity", severity)
        resource = "taxi-features" if fault_code == "F3" else "taxi-inference"
        kubectl("rollout", "status", f"deployment/{resource}", "--timeout=70s", timeout=80)
        faulty = stable_state(state, context, faulty_model)
        save_record(directory / "fault_active_snapshot.json", faulty)
        observed = probe.collect_window(
            context, faulty, directory / "fault-window", name="faulty", duration=60,
            minimum_requests=202, not_before=faulty.timestamp,
        )
        measured = observed["summary"]
        projection = public_projection(
            clean, measured, healthy, faulty, probe.config.serving_window,
        )
        if not any(projection[key] for key in (
            "prediction_error_high", "latency_high", "request_failures_high",
        )):
            raise RuntimeError("No measured fault crossed a registered threshold")
        report["faulty"] = public_summary(observed)
        report["public_projection"] = projection
        symptoms = tuple(label for key, label in (
            ("prediction_error_high", "PREDICTION_ANOMALY"), ("latency_high", "HIGH_LATENCY"),
            ("request_failures_high", "HIGH_ERROR_RATE"),
        ) if projection[key])
        incident, artifacts = collect_incident(
            context, symptoms, since_seconds=90, api_url=base_url,
        )
        if incident.observed_state.identity != faulty.identity:
            raise RuntimeError("Observed fault identity changed during collection")
        content = encode_artifact(projection)
        local_ref = create_evidence(context, "METRICS", content, now())
        incident = type(incident).model_validate(incident.model_copy(update={
            "timestamp": now(), "evidence": (*incident.evidence, local_ref),
        }))
        artifacts[local_ref.evidence_id] = content
        save_incident(incident, artifacts, directory / "captured_evidence")
        write_json(report_path, report)

        hosted = query_hosted(projection, arm, env_file)
        report["hosted"] = hosted
        if hosted["diagnosis"] is None:
            report["status"] = "ESCALATED" if hosted.get("source_diagnosis") else "PROVIDER_FAILED"
        else:
            diagnosis = bind_result(incident, hosted, local_ref)
            report["ranked_diagnosis"] = diagnosis.model_dump(mode="json")
            report["diagnosis_rank_metrics"] = rank_metrics(hosted, expected)
            write_json(report_path, report)
            report.update(recover(incident, diagnosis, healthy, started, clean, directory))
    except Exception as error:
        report["status"] = "UNRESOLVED"
        report["failure_type"] = type(error).__name__
        raise
    finally:
        report["elapsed_seconds"] = round(monotonic() - wall, 3)
        report["finished_at"] = now().isoformat()
        os.environ.pop("VERIMLOPS_EXECUTOR_KUBECONFIG", None)
        try:
            if fault_marker.exists():
                cmd(sys.executable, "fault_injection/manage_faults.py", "reset")
                report["reset_after_outcome"] = True
            clean_start(state, context, healthy)
            report["post_reset_healthy"] = True
        finally:
            write_json(report_path, report)
    print(f"{family} {arm}: {report['status']}", flush=True)


def export_results(run_root, output):
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    episodes = []
    for path in sorted(run_root.glob("*/*/episode_run.json")):
        report = read_json(path)
        hosted = report.get("hosted", {})
        workflow = report.get("workflow", {})
        usage = hosted.get("usage", {})
        rows.append({
            "fault": report["fault"], "arm": report["arm"], "provider": report["provider"],
            "mode": report["mode"], "evidence_sha256": hosted.get("evidence_sha256"),
            "status": report["status"], "model": usage.get("model"),
            **rank_metrics(hosted, CASES[report["fault"]][3]),
            "latency_ms": usage.get("latency_ms"), "input_tokens": usage.get("input_tokens"),
            "output_tokens": usage.get("output_tokens"),
            "estimated_cost_usd": usage.get("estimated_cost_usd"),
            "action": report.get("proposal", {}).get("action", {}).get("action_type"),
            "proposal_schema_valid": report.get("proposal_schema_valid"),
            "policy": workflow.get("policy_status", report.get("policy_status", "NOT_SUBMITTED")),
            "execution": workflow.get("execution_status"),
            "verification": workflow.get("formal_verification_status"),
            "fallback_verification": workflow.get("fallback_formal_verification_status"),
            "elapsed_seconds": report.get("elapsed_seconds"),
            "recovery_time_seconds": (
                workflow.get("elapsed_seconds", report.get("elapsed_seconds"))
                if report["status"] in {"VERIFIED_RECOVERY", "VERIFIED_FALLBACK"} else None
            ),
            "post_reset_healthy": report.get("post_reset_healthy"),
            "fault_mae_seconds": report.get("faulty", {}).get("mae_seconds"),
            "fault_p95_latency_ms": report.get("faulty", {}).get("p95_latency_ms"),
            "fault_error_rate": report.get("faulty", {}).get("error_rate"),
        })
        if (path.parent / "fault_active_snapshot.json").is_file():
            episodes.append(make_episode(baseline_root, path.parent, report, MANIFEST))
    if rows:
        with (output / "llm_benchmark.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, list(dict.fromkeys(key for row in rows for key in row)))
            writer.writeheader()
            writer.writerows(rows)
        (output / "episode_results.jsonl").write_text(
            "".join(episode.model_dump_json() + "\n" for episode in episodes), encoding="utf-8",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fault", choices=CASES)
    parser.add_argument("--arm", choices=ARMS)
    parser.add_argument("--export-only", action="store_true")
    args = parser.parse_args()
    if not args.run_id.isascii() or not args.run_id.replace("-", "").isalnum():
        parser.error("Run identifier must contain letters, digits or dashes")
    run_root = private / args.run_id
    if not args.export_only:
        for family in (args.fault,) if args.fault else CASES:
            for arm in (args.arm,) if args.arm else ARMS:
                directory = run_root / family / arm
                saved = directory / "episode_run.json"
                if saved.is_file():
                    if not read_json(saved).get("post_reset_healthy"):
                        raise RuntimeError(
                            f"Incomplete episode {family}/{arm} requires a clean reset "
                            "before starting a new run ID"
                        )
                    continue
                try:
                    run_episode(family, arm, args.env.resolve(), directory)
                except Exception as error:
                    path = directory / "episode_run.json"
                    if not path.is_file() or not read_json(path).get("post_reset_healthy"):
                        raise
                    print(f"{family} {arm}: {type(error).__name__}; healthy reset confirmed",
                          flush=True)
                finally:
                    export_results(run_root, args.output)
    export_results(run_root, args.output)


if __name__ == "__main__":
    main()
