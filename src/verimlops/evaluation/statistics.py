"""Matched-scenario bootstrap over episode-level paired differences."""

from collections.abc import Sequence
from dataclasses import dataclass
from random import Random
from statistics import mean


@dataclass(frozen=True)
class BootstrapInterval:
    estimate: float
    lower: float
    upper: float
    confidence: float
    samples: int
    seed: int


def paired_differences(left: Sequence[float], right: Sequence[float]) -> tuple[float, ...]:
    if len(left) != len(right):
        raise ValueError("Paired comparisons require equal scenario counts")
    if not left:
        raise ValueError("Paired comparisons require at least one scenario")
    return tuple(a - b for a, b in zip(left, right, strict=True))


def matched_bootstrap_interval(
    differences: Sequence[float],
    *,
    confidence: float = 0.95,
    samples: int = 10_000,
    seed: int = 0,
) -> BootstrapInterval:
    if not differences:
        raise ValueError("Bootstrap requires episode-level differences")
    if not 0 < confidence < 1 or samples < 100:
        raise ValueError("Invalid bootstrap configuration")
    random = Random(seed)
    count = len(differences)
    draws = sorted(
        mean(differences[random.randrange(count)] for _ in range(count)) for _ in range(samples)
    )
    alpha = (1 - confidence) / 2
    lower_index = max(0, int(alpha * samples))
    upper_index = min(samples - 1, int((1 - alpha) * samples) - 1)
    return BootstrapInterval(
        estimate=mean(differences),
        lower=draws[lower_index],
        upper=draws[upper_index],
        confidence=confidence,
        samples=samples,
        seed=seed,
    )
