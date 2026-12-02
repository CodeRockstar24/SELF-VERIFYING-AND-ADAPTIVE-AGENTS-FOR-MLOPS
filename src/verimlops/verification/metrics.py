"""Deterministic regression metrics for taxi trip-duration verification."""

from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite, sqrt

from verimlops.contracts.probes import WitnessPrediction


@dataclass(frozen=True)
class RegressionMetrics:
    mae_seconds: float
    rmse_seconds: float
    p95_absolute_error_seconds: float
    distinct_examples: int


def percentile(values: Iterable[float], quantile: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("Percentile requires at least one value")
    if not 0 <= quantile <= 1:
        raise ValueError("Quantile must be between zero and one")

    position = (len(ordered) - 1) * quantile
    lower_index = int(position)
    upper_index = min(lower_index + 1, len(ordered) - 1)
    fraction = position - lower_index
    return ordered[lower_index] + (ordered[upper_index] - ordered[lower_index]) * fraction


def compute_regression_metrics(
    predictions: Iterable[WitnessPrediction],
) -> RegressionMetrics:
    items = tuple(predictions)
    if not items:
        raise ValueError("Regression metrics require witness predictions")

    example_ids = [item.example_id for item in items]
    if len(example_ids) != len(set(example_ids)):
        raise ValueError("Witness example identifiers must be unique")

    absolute_errors: list[float] = []
    squared_errors: list[float] = []

    for item in items:
        if item.predicted_seconds is None:
            raise ValueError("Witness prediction is missing")
        if not isfinite(item.target_seconds) or not isfinite(item.predicted_seconds):
            raise ValueError("Witness values must be finite")

        error = item.predicted_seconds - item.target_seconds
        absolute_errors.append(abs(error))
        squared_errors.append(error * error)

    count = len(items)
    return RegressionMetrics(
        mae_seconds=sum(absolute_errors) / count,
        rmse_seconds=sqrt(sum(squared_errors) / count),
        p95_absolute_error_seconds=percentile(absolute_errors, 0.95),
        distinct_examples=len(set(example_ids)),
    )


def relative_mae_degradation(
    candidate_mae_seconds: float,
    clean_mae_seconds: float,
) -> float:
    if not isfinite(candidate_mae_seconds) or not isfinite(clean_mae_seconds):
        raise ValueError("MAE values must be finite")
    if candidate_mae_seconds < 0:
        raise ValueError("Candidate MAE cannot be negative")
    if clean_mae_seconds <= 0:
        raise ValueError("Clean-reference MAE must be greater than zero")

    return (candidate_mae_seconds - clean_mae_seconds) / clean_mae_seconds
