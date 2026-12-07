"""Write a paper-ready report from the validated live experiment records."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from statistics import mean, median

import matplotlib.pyplot as plt
from run_live_episode_matrix import ARMS, CASES

from verimlops.contracts import EpisodeResult, decode

LABELS = {"B1": "GPT", "B2": "Gemini", "B3": "Claude", "B4": "Llama", "A3": "All four"}
FAULT_LABELS = {
    "WRONG_MODEL": "Wrong model", "INFERENCE_LATENCY": "Inference latency",
    "DEPENDENCY_OUTAGE": "Dependency outage",
}
VERIFIED = {"VERIFIED_RECOVERY", "VERIFIED_FALLBACK"}
OUTCOME_LABELS = {
    "VERIFIED_RECOVERY": "verified recoveries",
    "VERIFIED_FALLBACK": "verified fallbacks",
    "ESCALATED": "escalations",
}


def read_results(folder):
    episodes = tuple(
        decode(EpisodeResult, line)
        for line in (folder / "episode_results.jsonl").read_text(encoding="utf-8").splitlines()
    )
    with (folder / "llm_benchmark.csv").open(newline="", encoding="utf-8") as file:
        rows = tuple(csv.DictReader(file))
    expected = {(family, arm) for family in CASES for arm in ARMS}
    row_keys = {(row["fault"], row["arm"]) for row in rows}
    episode_keys = {(episode.scenario.fault_family, episode.scenario.arm) for episode in episodes}
    if (
        len(rows) != len(expected) or len(episodes) != len(expected)
        or row_keys != expected or episode_keys != expected
    ):
        raise ValueError("The report requires one live episode for every fault and test setup")
    return rows, episodes


def arm_table(rows):
    lines = [
        "| Test setup | Top-1 | Top-3 | MRR | Approved | Verified | "
        "Median verified recovery time | Mean live LLM time | Reference cost (USD) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm, label in LABELS.items():
        group = tuple(row for row in rows if row["arm"] == arm)
        top1 = sum(int(row["recall_at_1"] or 0) for row in group)
        top3 = sum(int(row["recall_at_3"] or 0) for row in group)
        mrr = mean(float(row["mrr"] or 0) for row in group)
        approved = sum(row["policy"] == "APPROVED" for row in group)
        recovered = sum(row["status"] in VERIFIED for row in group)
        durations = [
            float(row["recovery_time_seconds"]) for row in group if row["recovery_time_seconds"]
        ]
        recovery_time = f"{median(durations):.1f} s" if durations else "—"
        latencies = [float(row["latency_ms"]) / 1000 for row in group if row["latency_ms"]]
        latency = f"{mean(latencies):.2f} s" if latencies else "—"
        cost = sum(float(row["estimated_cost_usd"] or 0) for row in group)
        lines.append(
            f"| {label} | {top1}/3 | {top3}/3 | {mrr:.3f} | {approved}/3 | "
            f"{recovered}/3 | {recovery_time} | {latency} | {cost:.6f} |"
        )
    return lines


def result_label(row):
    if row["status"] in VERIFIED:
        return "Verified fallback" if row["status"] == "VERIFIED_FALLBACK" else "Verified recovery"
    if row["status"] == "ESCALATED":
        return "Escalated"
    if row["status"] == "PROVIDER_FAILED":
        return "Provider failure"
    if row["status"] == "REJECTED":
        return "Policy rejected"
    if row["execution"] == "APPLIED":
        return "Applied, unverified"
    return "Unresolved"


def outcome_plot(rows, destination):
    by_key = {(row["fault"], row["arm"]): row for row in rows}
    values = [[result_label(by_key[(fault, arm)]) for arm in LABELS] for fault in FAULT_LABELS]
    colors = {
        "Verified recovery": "#c8e7d7", "Verified fallback": "#c8e7d7",
        "Escalated": "#fae5b9", "Provider failure": "#efd7d6",
        "Policy rejected": "#efd7d6", "Applied, unverified": "#efd7d6", "Unresolved": "#efd7d6",
    }
    fig, axis = plt.subplots(figsize=(11, 3.1), layout="constrained")
    axis.axis("off")
    table = axis.table(
        cellText=values, cellColours=[[colors[item] for item in row] for row in values],
        colLabels=list(LABELS.values()), rowLabels=list(FAULT_LABELS.values()), loc="center",
        cellLoc="center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(9.5)
    table.scale(1, 2.15)
    for cell in table.get_celld().values():
        cell.set_edgecolor("#c5cbd2")
    axis.set_title("Observed outcomes from 15 live Kubernetes episodes", pad=10)
    fig.savefig(destination, dpi=240, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def report(folder):
    rows, episodes = read_results(folder)
    outcomes = Counter(episode.outcome.status for episode in episodes)
    cloud_runs = sum(len(episode.costs) for episode in episodes)
    dataset = episodes[0].dataset
    partitions = {partition.role: partition.row_count for partition in dataset.partitions}
    projections = {
        fault: {row["evidence_sha256"] for row in rows if row["fault"] == fault} for fault in CASES
    }
    lines = [
        "# Live Kubernetes evaluation with four hosted LLMs",
        "",
        "We ran three controlled faults using GPT, Gemini, Claude, Llama, and a deterministic "
        "four-model vote. Each episode started from the approved XGBoost deployment. The fault "
        "was injected into the local Kubernetes service and measured with 202 requests. "
        "Hosted models received only categorical observations with pseudonymous component names. "
        f"The episode records contain usage for {cloud_runs} hosted model diagnoses. Each "
        "ensemble episode called four models before aggregation.",
        "",
        "The controller authorized an allowlisted proposal when the observed state supported "
        "a repair and the highest-ranked component was the inference deployment. Independent "
        "verification required two 60-second windows and a 120-second soak. It measured "
        "prediction error, latency, errors, and throughput, and bound responses to the expected "
        "deployment identity. Resets after the recorded outcome do not count as recovery.",
        "",
        f"The frozen baseline was calibrated on {partitions['calibration']} separate "
        f"September trips. Recovery verification used an October pool of "
        f"{partitions['witness']} trips. The local seed was held fixed at 101. "
        "The frozen gates capped p95 latency at 500 ms, request errors at 1%, absolute "
        "prediction MAE at 571 seconds, and relative MAE degradation at 10%. "
        "Verified throughput needed to reach 95% of the clean baseline.",
        "",
        "## Results",
        "",
        *arm_table(rows),
        "",
        "| Fault | GPT | Gemini | Claude | Llama | All four | Identical hosted evidence |",
        "|---|---|---|---|---|---|---|",
    ]
    by_key = {(row["fault"], row["arm"]): row for row in rows}
    for fault, label in FAULT_LABELS.items():
        results = " | ".join(result_label(by_key[(fault, arm)]) for arm in LABELS)
        matched = "Yes" if len(projections[fault]) == 1 and "" not in projections[fault] else "No"
        lines.append(f"| {label} | {results} | {matched} |")
    lines.extend([
        "",
        "| Measured fault | Median MAE (s) | Median p95 (ms) | Median request error rate |",
        "|---|---:|---:|---:|",
    ])
    for fault, label in FAULT_LABELS.items():
        group = tuple(row for row in rows if row["fault"] == fault)
        values = []
        for field, format_spec in (
            ("fault_mae_seconds", ".1f"), ("fault_p95_latency_ms", ".1f"),
            ("fault_error_rate", ".1%"),
        ):
            available = [float(row[field]) for row in group if row[field]]
            values.append(format(median(available), format_spec) if available else "—")
        lines.append(f"| {label} | {' | '.join(values)} |")
    lines.extend([
        "",
        "The run recorded " + ", ".join(
            f"{count} {OUTCOME_LABELS.get(name, name.replace('_', ' ').lower() + ' outcomes')}"
            for name, count in sorted(outcomes.items())
        ) + ".",
        "",
        "Recovery rates include all three faults. A dependency outage may correctly escalate "
        "because the restricted executor repairs only inference. A provider failure or "
        "unverified execution does not count as recovery. Reference costs are estimated from "
        "tokens at the study rates. The sample has one episode per fault and setup. It supports "
        "descriptive comparisons and an integration demonstration. A larger study is needed "
        "to establish whether one model reliably recovers more incidents than another.",
        "",
    ])
    audit_path = folder / "final_audit.json"
    if audit_path.is_file():
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        mae = audit["audit"]["mae_seconds"]
        mae_text = f"{mae:.1f} seconds" if mae is not None else "unavailable"
        lines.extend([
            "## Held-out deployment audit",
            "",
            f"The final approved deployment scored {audit['audit']['status']} on "
            f"{audit['offered_requests']} separate December 2025 TLC trips. "
            f"{audit['successful_requests']} requests succeeded. MAE was {mae_text} "
            f"and p95 latency was {audit['p95_latency_ms']:.1f} ms. This is one audit of "
            "the restored deployment. These trips were kept outside provider diagnosis and "
            "recovery verification. [NYC TLC trip data]"
            "(https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page)",
            "",
            "[Audit record](final_audit.json)",
            "",
        ])
    lines.extend([
        "## Evidence and reproduction",
        "",
        "- [Run-level benchmark CSV](llm_benchmark.csv)",
        "- [Validated episode records](episode_results.jsonl)",
        "- [Outcome figure](live_outcomes.png)",
        "- [Reproduction instructions](reproduction.md)",
        "- [Separate automatic rollback challenge](../two_provider_study/paper_evaluation.md)",
    ])
    startup = folder / "startup_attempt.json"
    if startup.is_file():
        lines.append("- [Preserved startup attempt](startup_attempt.json)")
    for filename, title in (
        ("model_metrics.json", "Good and bad model measurements"),
        ("platform_smoke_test.txt", "Final platform smoke test"),
        ("kubernetes_resources.txt", "Kubernetes resources and logs"),
        ("validation_checks.txt", "Test, lint, and type-check results"),
    ):
        if (folder / filename).is_file():
            lines.append(f"- [{title}]({filename})")
    (folder / "experiment_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    outcome_plot(rows, folder / "live_outcomes.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    report(parser.parse_args().results)


if __name__ == "__main__":
    main()
