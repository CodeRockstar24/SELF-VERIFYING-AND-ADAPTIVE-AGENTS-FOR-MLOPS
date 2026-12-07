"""Figures generated only from validated saved episode records."""

from collections import defaultdict
from pathlib import Path

import matplotlib.pyplot as plt

from verimlops.contracts.experiments import EpisodeResult


def recovery_rate_by_arm(episodes: tuple[EpisodeResult, ...], output: str | Path) -> Path:
    if not episodes:
        raise ValueError("Cannot plot without episode records")
    totals: dict[str, int] = defaultdict(int)
    recovered: dict[str, int] = defaultdict(int)
    for item in episodes:
        if item.scenario.fault_family == "HEALTHY_CONTROL":
            continue
        arm = item.context.experiment_arm
        totals[arm] += 1
        recovered[arm] += item.outcome.status in {"VERIFIED_RECOVERY", "VERIFIED_FALLBACK"}
    arms = sorted(totals)
    if not arms:
        raise ValueError("No faulty episodes to plot")
    rates = [recovered[arm] / totals[arm] for arm in arms]
    figure, axis = plt.subplots(figsize=(7, 4))
    axis.bar(arms, rates, color="#0b4f6c")
    axis.set_ylim(0, 1)
    axis.set_ylabel("Verified recovery rate")
    axis.set_xlabel("Experimental arm")
    axis.set_title("Verified recovery by arm")
    figure.tight_layout()
    destination = Path(output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(destination, dpi=180)
    plt.close(figure)
    return destination
