from datetime import timedelta

import pytest

from verimlops.contracts.examples import CONTEXT, NOW, RESOURCE, identity, state
from verimlops.contracts.probes import (
    DatasetPartition,
    ProbeObservation,
    ProbeWindow,
    WitnessPrediction,
)
from verimlops.verification.config import (
    FreshnessConfig,
    RegressionQualityConfig,
    ServingWindowConfig,
    SustainedRecoveryConfig,
    VerificationConfig,
)
from verimlops.verification.engine import IndependentVerifier
from verimlops.verification.metrics import compute_regression_metrics, relative_mae_degradation


def config(*, calibrated: bool = True) -> VerificationConfig:
    return VerificationConfig(
        schema_version="1.0.0",
        policy_version="verification-test-v1",
        freshness=FreshnessConfig(maximum_evidence_age_seconds=15),
        serving_window=ServingWindowConfig(
            duration_seconds=60,
            minimum_offered_requests=2,
            maximum_error_rate=0.01,
            maximum_p95_latency_ms=500.0,
            minimum_throughput_ratio=0.95,
            minimum_distinct_witness_examples=2,
        ),
        sustained_recovery=SustainedRecoveryConfig(
            required_passing_windows=2,
            soak_duration_seconds=120,
            serving_horizon_seconds=600,
            maximum_repair_proposals=2,
        ),
        regression_quality=RegressionQualityConfig(
            target="trip_duration",
            unit="seconds",
            witness_mae_ceiling_seconds=2.0 if calibrated else None,
            maximum_relative_mae_degradation=0.2 if calibrated else None,
            calibration_status="FROZEN" if calibrated else "REQUIRED",
        ),
    )


def witness_partition() -> DatasetPartition:
    return DatasetPartition(
        partition_id="part-00000000000000000000000000000003",
        role="witness",
        manifest_digest="sha256:" + "9" * 64,
        starts_at=NOW - timedelta(days=2),
        ends_at=NOW - timedelta(days=1),
        row_count=100,
        target="trip_duration",
        unit="seconds",
    )


def window(
    name: str,
    start_offset: int,
    duration: int = 60,
    *,
    error_seconds: float = 1.0,
    missing: bool = False,
    wrong_state: bool = False,
    model: str = "new_model",
) -> ProbeWindow:
    start = NOW + timedelta(seconds=start_offset)
    end = start + timedelta(seconds=duration)
    offered = 2 * duration // 60
    expected = state().model_copy(
        update={
            "record_id": f"expected-{name}",
            "identity": identity(model),
            "timestamp": start,
        }
    )
    served = state().model_copy(
        update={
            "record_id": f"served-{name}",
            "identity": identity() if wrong_state else identity(model),
            "timestamp": start,
        }
    )
    count = offered - 1 if missing else offered
    observations = tuple(
        ProbeObservation(
            schema_version="1.0.0",
            record_type="ProbeObservation",
            record_id=f"obs-{name}-{index}",
            context=CONTEXT,
            timestamp=start + timedelta(milliseconds=100 + index),
            source="synthetic-probe",
            synthetic=True,
            request_id=f"request-{name}-{index}",
            window_id=name,
            resource=RESOURCE,
            started_at=start + timedelta(milliseconds=index),
            finished_at=start + timedelta(milliseconds=100 + index),
            latency_ms=100.0,
            status="SUCCESS",
            served_state=served,
            witness=WitnessPrediction(
                partition_id=witness_partition().partition_id,
                partition_role="witness",
                example_id=f"example-{name}-{index}",
                target_seconds=600.0,
                predicted_seconds=600.0 + error_seconds,
            ),
        )
        for index in range(count)
    )
    return ProbeWindow(
        schema_version="1.0.0",
        record_type="ProbeWindow",
        record_id=f"record-{name}",
        context=CONTEXT,
        timestamp=end,
        source="synthetic-probe",
        synthetic=True,
        window_id=name,
        resource=RESOURCE,
        starts_at=start,
        ends_at=end,
        offered_requests=offered,
        offered_rate_rps=offered / duration,
        witness_partition=witness_partition(),
        expected_state=expected,
        observations=observations,
    )


def test_regression_metrics_and_relative_degradation() -> None:
    predictions = tuple(item.witness for item in window("metrics", 5).observations)
    actual = tuple(item for item in predictions if item is not None)
    metrics = compute_regression_metrics(actual)
    assert metrics.mae_seconds == 1.0
    assert metrics.rmse_seconds == 1.0
    assert relative_mae_degradation(1.1, 1.0) == pytest.approx(0.1)


def test_healthy_window_passes() -> None:
    item = window("healthy", 5)
    decision = IndependentVerifier(config()).evaluate_window(
        item,
        evaluated_at=item.timestamp,
        clean_witness_mae_seconds=1.0,
        clean_throughput_rps=item.offered_rate_rps,
    )
    assert decision.status == "PASS"


def test_uncalibrated_quality_is_inconclusive() -> None:
    item = window("uncalibrated", 5)
    decision = IndependentVerifier(config(calibrated=False)).evaluate_window(
        item,
        evaluated_at=item.timestamp,
        clean_witness_mae_seconds=1.0,
        clean_throughput_rps=item.offered_rate_rps,
    )
    assert decision.status == "INCONCLUSIVE"
    assert "QUALITY_THRESHOLDS_NOT_FROZEN" in decision.gates[-1].reason_codes


def test_prediction_degradation_fails() -> None:
    item = window("quality-fail", 5, error_seconds=10.0)
    decision = IndependentVerifier(config()).evaluate_window(
        item,
        evaluated_at=item.timestamp,
        clean_witness_mae_seconds=1.0,
        clean_throughput_rps=item.offered_rate_rps,
    )
    assert decision.status == "FAIL"


def test_missing_observations_are_inconclusive() -> None:
    item = window("missing", 5, missing=True)
    decision = IndependentVerifier(config()).evaluate_window(
        item,
        evaluated_at=item.timestamp,
        clean_witness_mae_seconds=1.0,
        clean_throughput_rps=item.offered_rate_rps,
    )
    assert decision.status == "INCONCLUSIVE"


def test_wrong_model_state_fails() -> None:
    item = window("wrong-state", 5, wrong_state=True)
    decision = IndependentVerifier(config()).evaluate_window(
        item,
        evaluated_at=item.timestamp,
        clean_witness_mae_seconds=1.0,
        clean_throughput_rps=item.offered_rate_rps,
    )
    assert decision.status == "FAIL"


def test_sustained_two_windows_and_soak_pass() -> None:
    first = window("first", 5)
    second = window("second", 65)
    soak = window("soak", 125, duration=120)
    decision = IndependentVerifier(config()).evaluate_sustained(
        (first, second),
        soak,
        evaluated_at=soak.timestamp,
        clean_witness_mae_seconds=1.0,
        clean_throughput_rps=2 / 60,
    )
    assert decision.status == "PASS"


def test_overlapping_windows_are_inconclusive() -> None:
    first = window("overlap-first", 5)
    second = window("overlap-second", 50)
    soak = window("overlap-soak", 125, duration=120)
    decision = IndependentVerifier(config()).evaluate_sustained(
        (first, second),
        soak,
        evaluated_at=soak.timestamp,
        clean_witness_mae_seconds=1.0,
        clean_throughput_rps=2 / 60,
    )
    assert decision.status == "INCONCLUSIVE"
