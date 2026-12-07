"""Export and validate measured pilot episodes without copying raw telemetry or credentials."""

import argparse
import csv
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean

from verimlops.contracts import ActionProposal, EpisodeResult, RankedDiagnosis, decode, fingerprint
from verimlops.contracts.actions import ActionExecutionRecord, PolicyDecision, StateSnapshot
from verimlops.contracts.experiments import CostRecord, ExperimentScenario
from verimlops.contracts.outcomes import CompensationPlan, RecoveryOutcome, VerificationDecision
from verimlops.contracts.probes import DatasetManifest, DatasetPartition

CASES = {
    "WRONG_MODEL": "HIGH",
    "INFERENCE_LATENCY": "LOW",
    "DEPENDENCY_OUTAGE": "LOW",
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def parse(contract, record):
    return decode(contract, json.dumps(record))


def date(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def dataset_for(root, context, timestamp, manifest_path):
    workload = root.parent / "witness_seed101.json"
    metadata = read(manifest_path)
    calibration = root / "calibration_workload.json"
    samples = {
        "calibration": (calibration, "2025-09-01", "2025-10-01"),
        "witness": (workload, "2025-10-01", "2025-11-01"),
    }
    partitions = []
    for entry in metadata["partitions"]:
        role = entry["role"]
        digest = entry["sha256"]
        starts, ends, count = (
            entry["start_date_inclusive"], entry["end_date_exclusive"], entry["row_count"]
        )
        if role in samples:
            sample, starts, ends = samples[role]
            digest = hashlib.sha256(sample.read_bytes()).hexdigest()
            count = len(read(sample)["records"])
        partitions.append(
            DatasetPartition(
                partition_id=f"part-{digest[:32]}",
                role=role,
                manifest_digest=f"sha256:{digest}",
                starts_at=datetime.fromisoformat(starts).replace(tzinfo=UTC),
                ends_at=datetime.fromisoformat(ends).replace(tzinfo=UTC),
                row_count=count,
                target="trip_duration",
                unit="seconds",
            )
        )
    manifest_digest = hashlib.sha256(
        json.dumps([p.model_dump(mode="json") for p in partitions], sort_keys=True).encode()
    ).hexdigest()
    return DatasetManifest(
        schema_version="1.0.0",
        record_type="DatasetManifest",
        record_id=f"local-data-{context.incident_id}",
        context=context,
        timestamp=timestamp,
        source="local-pilot-dataset",
        synthetic=False,
        dataset_digest=f"sha256:{manifest_digest}",
        partitions=tuple(partitions),
    )


def make_episode(root, directory, report, manifest):
    diagnosis = (
        parse(RankedDiagnosis, report["ranked_diagnosis"])
        if "ranked_diagnosis" in report else None
    )
    checkpoint = decode(StateSnapshot, (directory / "fault_active_snapshot.json").read_bytes())
    context = checkpoint.context
    started = date(report["incident_started_at"])
    workflow = report.get("workflow", {})
    finished = date(workflow["finished_at"]) if workflow else (
        date(report["finished_at"]) if report.get("finished_at")
        else diagnosis.timestamp if diagnosis else checkpoint.timestamp
    )
    common = {
        "schema_version": "1.0.0",
        "context": context,
        "timestamp": finished,
        "source": "local-pilot-export",
        "synthetic": False,
    }
    dataset = dataset_for(root, context, started, manifest)
    scenario = ExperimentScenario(
        **(common | {"timestamp": started}),
        record_type="ExperimentScenario",
        record_id=f"scenario-{context.incident_id}",
        fault_family=report["fault"],
        severity=CASES[report["fault"]],
        arm=context.experiment_arm,
        resource=checkpoint.resource,
        dataset_manifest_digest=fingerprint(dataset),
        model_digest=checkpoint.identity.model_digest,
        configuration_digest=checkpoint.identity.configuration_digest,
        deadline_seconds=600,
    )
    verification = parse(VerificationDecision, report["independent_verification"]) if (
        "independent_verification" in report
    ) else None
    fallback = parse(VerificationDecision, report["fallback_verification"]) if (
        "fallback_verification" in report
    ) else None
    if report["status"] in {"VERIFIED_RECOVERY", "VERIFIED_FALLBACK", "RESTORED_CONFIGURATION"}:
        outcome_status = report["status"]
    elif report["status"].startswith("ABSTAIN") or report["status"] == "ESCALATED":
        outcome_status = "ESCALATED"
    elif report["status"] == "REJECTED":
        outcome_status = "REJECTED_BY_POLICY"
    elif workflow.get("configuration_restored"):
        outcome_status = "UNVERIFIED_RESTORATION"
    else:
        outcome_status = "UNRESOLVED"
    reasons = workflow.get("reason_codes") or [report["status"]]
    outcome = RecoveryOutcome(
        **common,
        record_type="RecoveryOutcome",
        record_id=f"outcome-{context.incident_id}",
        status=outcome_status,
        configuration_restored=workflow.get("configuration_restored"),
        service_verified=outcome_status in {"VERIFIED_RECOVERY", "VERIFIED_FALLBACK"},
        verification=fallback if fallback is not None else verification,
        reason_codes=tuple(reasons),
    )
    usages = report.get("hosted", {}).get("member_usage") or (
        {"llama-local": report["usage"]} if report.get("usage") else {}
    )
    costs = tuple(
        CostRecord(
            **common,
            record_type="CostRecord",
            record_id=f"cost-{provider}-{context.incident_id}",
            model_id=provider,
            input_tokens=usage["input_tokens"],
            output_tokens=usage["output_tokens"],
            tool_calls=0,
            cost_usd=usage.get("estimated_cost_usd") or 0.0,
        )
        for provider, usage in usages.items() if "input_tokens" in usage
    )
    records = {
        name: (parse(contract, report[field]),) if field in report else ()
        for name, field, contract in (
            ("proposals", "proposal", ActionProposal),
            ("policy_decisions", "policy_decision", PolicyDecision),
            ("executions", "execution", ActionExecutionRecord),
        )
    }
    for name, field, contract in (
        ("proposals", "fallback_proposal", ActionProposal),
        ("policy_decisions", "fallback_policy", PolicyDecision),
        ("executions", "fallback_execution", ActionExecutionRecord),
    ):
        if field in report:
            records[name] += (parse(contract, report[field]),)
    episode = EpisodeResult(
        **common,
        record_type="EpisodeResult",
        record_id=f"result-{context.incident_id}",
        scenario=scenario,
        dataset=dataset,
        fault_injected_at=started,
        diagnosis=diagnosis,
        **records,
        verifications=tuple(decision for decision in (verification, fallback) if decision),
        compensations=((parse(CompensationPlan, report["fallback_plan"]),)
                       if "fallback_plan" in report else ()),
        final_audit=None,
        outcome=outcome,
        costs=costs,
        duration_seconds=(finished - started).total_seconds(),
    )
    assert decode(EpisodeResult, episode.model_dump_json()) == episode
    return episode


def summarize(output, reports, episodes, calibration, prior_attempts):
    with (output / "llm_benchmark.csv").open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    assert len(rows) == 15
    hosted = {row["provider"]: row for row in read(output / "live_api_checks.json")}
    source_label = (
        "The pilot calibrates with 400 unique September trips and probes against 402 unique "
        "October witness trips from [NYC TLC](https://"
        "www.nyc.gov/site/tlc/about/tlc-trip-record-data.page). "
        "Training and audit partition descriptions come from "
        "Javon’s manifest. The pilot did not use audit rows."
    )
    lines = [
        "# VeriMLOps local experiment results",
        "",
        "## Local Kubernetes recovery pilot",
        "",
        source_label,
        "",
        "The calibration-only MAE ceiling was "
        f"{calibration['absolute_mae_ceiling_seconds']} seconds. "
        "The relative degradation limit was 10%. Verification bound successful responses to the "
        "unchanged observed inference pod and required "
        "two 60-second windows and a 120-second soak.",
        "",
        "| Fault | Measured fault | Controller | Verification | Time to result |",
        "|---|---|---|---|---:|",
    ]
    episode_by_fault = {episode.scenario.fault_family: episode for episode in episodes}
    for fault in CASES:
        entry = reports.get(fault)
        if entry is None:
            lines.append(f"| {fault} | Unavailable | — | — | — |")
            continue
        measured = entry.get("faulty", {})
        if fault == "WRONG_MODEL" and measured.get("mae_seconds") is not None:
            detail = f"MAE {entry['healthy']['mae_seconds']:.1f} → {measured['mae_seconds']:.1f} s"
        elif fault == "INFERENCE_LATENCY" and measured.get("p95_latency_ms") is not None:
            detail = (
                f"p95 {entry['healthy']['p95_latency_ms']:.1f} → "
                f"{measured['p95_latency_ms']:.1f} ms"
            )
        elif measured.get("error_rate") is not None:
            detail = f"{measured['error_rate']:.0%} request failures"
        else:
            detail = "Measurement incomplete"
        run = entry.get("workflow", {})
        policy = run.get("policy_status", entry.get("policy_status", "NOT_EVALUATED"))
        verification = run.get(
            "formal_verification_status", entry.get("verification_status", "NOT_RUN")
        )
        episode = episode_by_fault.get(fault)
        duration = f"{episode.duration_seconds:.1f} s" if episode else "—"
        lines.append(f"| {fault} | {detail} | {policy} | {verification} | {duration} |")
    lines += [
        "",
        "Each Kubernetes episode uses the live, local "
        "Llama adapter. Cleanup is excluded from recovery. "
        "The restricted executor can repair the inference "
        "deployment. An outage in the feature deployment "
        "requires an authorized escalation path.",
        "",
        "## Matched diagnosis benchmark",
        "",
        "All 15 rows use fictional evidence. GPT and Claude use live hosted calls, Llama runs live "
        "locally, and Gemini uses a hand-authored mock. The ensemble reuses those replies. This "
        "benchmark measures entity localization and proposal handoff on fixtures. The Kubernetes "
        "pilot above provides the live recovery measurements.",
        "",
        "| Arm | Inputs | Recall@1 | Recall@3 | MRR |",
        "|---|---|---:|---:|---:|",
    ]
    for arm in ("B1", "B2", "B3", "B4", "A3"):
        group = [row for row in rows if row["arm"] == arm]
        label = group[0]["provider"]
        values = [
            mean(float(row[metric] or 0) for row in group)
            for metric in ("recall_at_1", "recall_at_3", "mrr")
        ]
        lines.append(f"| {arm} {label} | {group[0]['response_mode']} | "
                     f"{values[0]:.3f} | {values[1]:.3f} | {values[2]:.3f} |")
    lines += [
        "",
        f"Hosted capability checks passed for "
        f"{', '.join(name for name, row in hosted.items() if row['status'] == 'PASS')}. "
        "Uncached-token estimates use the published [OpenAI model "
        "rates](https://developers.openai.com/api/docs/models/gpt-4.1-mini) "
        "and [Claude rates](https://platform.claude.com/docs/en/about-claude/pricing). "
        "The ensemble cost column sums its source calls "
        "and does not represent an additional charge.",
        "",
        "## Scope",
        "",
        "This is a one-seed pilot. The dataset, thresholds, and diagnostics were developed on team "
        "fault scenarios. Keep the synthetic diagnosis benchmark and Kubernetes recovery results "
        "separate when writing the paper. Additional "
        "matched deployment runs, calibrated replication, "
        "and independent audit are required for general comparative recovery claims.",
        "",
    ]
    checks = [
        ("pytest_check.txt", "Unit and integration tests"),
        ("ruff_check.txt", "Repository-wide Ruff"),
        ("mypy_check.txt", "Repository-wide mypy"),
    ]
    lines += ["## Reproduction checks", ""]
    for filename, description in checks:
        check = output / filename
        if check.exists():
            results = check.read_text(encoding="utf-8").splitlines()
            exit_status = next((line for line in results if line.startswith("Exit code:")), "")
            lines.append(f"- {description}. {exit_status}. [{filename}]({filename})")
    lines.append("")
    if prior_attempts:
        prior = prior_attempts[0]
        lines += [
            "## Preserved retry",
            "",
            f"The first live latency attempt ended `{prior['status']}` after an HTTP error during "
            "post-repair observation. Its policy and execution records remain in "
            "`episode_results.jsonl`. The latency row above reports the separate retry.",
            "",
        ]
    (output / "experiment_summary.md").write_text("\n".join(lines), encoding="utf-8")


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--run-root", type=Path, required=True)
    args.add_argument("--manifest", type=Path, required=True)
    args.add_argument("--output", type=Path, required=True)
    args = args.parse_args()
    output = args.output
    reports, episodes, prior_attempts = {}, [], []
    for case in CASES:
        if case == "INFERENCE_LATENCY":
            previous = args.run_root / "inference_latency_attempt1"
            prior_path = previous / "episode_run.json"
            if prior_path.exists():
                prior = read(prior_path)
                prior_attempts.append(prior)
                write(output / "episode_inference_latency_attempt1.json", prior)
                episodes.append(make_episode(args.run_root, previous, prior, args.manifest))
        directory = args.run_root / case.lower()
        path = directory / "episode_run.json"
        if not path.exists():
            continue
        report = read(path)
        reports[case] = report
        write(output / f"episode_{case.lower()}.json", report)
        if (directory / "fault_active_snapshot.json").exists() and report["status"] != "STARTED":
            episodes.append(make_episode(args.run_root, directory, report, args.manifest))
    (output / "episode_results.jsonl").write_text(
        "".join(episode.model_dump_json() + "\n" for episode in episodes), encoding="utf-8"
    )
    calibration = read(args.run_root / "calibration_summary.json")
    model = reports.get("WRONG_MODEL", {})
    write(output / "model_metrics.json", {
        "calibration": calibration,
        "healthy_xgboost": model.get("healthy"),
        "faulty_baseline": model.get("faulty"),
        "post_repair": model.get("verification", {}).get("windows"),
    })
    summarize(output, reports, episodes, calibration, prior_attempts)
    print(f"Exported {len(episodes)} schema-validated Kubernetes episode records.")


if __name__ == "__main__":
    main()
