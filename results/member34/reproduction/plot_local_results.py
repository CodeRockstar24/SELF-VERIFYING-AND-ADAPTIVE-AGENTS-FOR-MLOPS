"""Plot the observed impact of each Kubernetes fault and its measured outcome."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def read_case(root: Path, name: str) -> dict:
    return json.loads((root / f"episode_{name}.json").read_text(encoding="utf-8"))


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("results", type=Path)
    root = args.parse_args().results

    specs = [
        ("wrong_model", "Wrong model", "Prediction MAE (s)", "mae_seconds"),
        ("inference_latency", "Inference latency", "p95 latency (ms)", "p95_latency_ms"),
        ("dependency_outage", "Dependency outage", "Failed requests (%)", "error_rate"),
    ]
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.5), layout="constrained")
    fig.suptitle("Local Kubernetes fault pilot", fontsize=14, fontweight="bold")
    for axis, (case, title, unit, metric) in zip(axes, specs, strict=True):
        record = read_case(root, case)
        multiplier = 100 if metric == "error_rate" else 1
        values = [record[window][metric] * multiplier for window in ("healthy", "faulty")]
        names = ["Healthy", "Faulty"]
        colors = ["#537B9E", "#C96D4F"]
        windows = record.get("verification", {}).get("windows", [])
        if windows:
            names.append("After repair")
            colors.append("#45877B")
            values.append(windows[0][metric] * multiplier)
        axis.set_title(title, fontsize=10, fontweight="semibold")
        bars = axis.bar(names, values, color=colors, width=0.63)
        axis.bar_label(bars, labels=[f"{value:.1f}" for value in values], padding=4, fontsize=8)
        axis.set_ylabel(unit, fontsize=9)
        axis.set_ylim(0, 1.18 * max(values))
        axis.tick_params(axis="x", labelsize=8)
        axis.tick_params(axis="y", labelsize=8)
        axis.spines[["top", "right"]].set_visible(False)
        axis.yaxis.grid(color="#E9EDF0", linewidth=0.8)
        axis.set_axisbelow(True)
        footer = {
            "VERIFIED_RECOVERY": "Independent verification passed",
            "ABSTAIN_OUT_OF_SCOPE": "Escalated outside executor scope",
        }.get(record["status"], f"Outcome: {record['status']}")
        axis.set_xlabel(footer, fontsize=8, labelpad=8)
    fig.savefig(root / "kubernetes_pilot_results.png", dpi=230)


if __name__ == "__main__":
    main()
