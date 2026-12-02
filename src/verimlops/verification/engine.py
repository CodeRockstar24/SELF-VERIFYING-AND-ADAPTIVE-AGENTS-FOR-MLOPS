"""Three-valued verification for one window and sustained recovery."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from math import ceil
from typing import Literal

from verimlops.contracts.outcomes import (
    Decision,
    GateResult,
    VerificationDecision,
    VerificationMeasurements,
)
from verimlops.contracts.probes import ProbeWindow, WitnessPrediction
from verimlops.verification.config import VerificationConfig
from verimlops.verification.metrics import (
    compute_regression_metrics,
    percentile,
    relative_mae_degradation,
)

GateName = Literal["FRESHNESS", "STATE", "WORKLOAD", "ERRORS", "LATENCY", "THROUGHPUT", "QUALITY"]


def _gate(name: GateName, status: Decision, reason: str) -> GateResult:
    return GateResult(gate=name, status=status, reason_codes=(reason,))


def _overall(gates: Iterable[GateResult]) -> Decision:
    statuses = {gate.status for gate in gates}
    if "FAIL" in statuses:
        return "FAIL"
    if "INCONCLUSIVE" in statuses:
        return "INCONCLUSIVE"
    return "PASS"


class IndependentVerifier:
    """Pure verifier: no proposer state, mutations, hidden audit data, or I/O."""

    def __init__(self, config: VerificationConfig) -> None:
        self.config = config

    def evaluate_window(
        self,
        window: ProbeWindow,
        *,
        evaluated_at: datetime,
        clean_witness_mae_seconds: float,
        clean_throughput_rps: float,
        stage: Literal["WINDOW", "SOAK", "COMPENSATION"] = "WINDOW",
    ) -> VerificationDecision:
        duration = (window.ends_at - window.starts_at).total_seconds()
        observations = window.observations
        successful = tuple(item for item in observations if item.status == "SUCCESS")
        predictions: tuple[WitnessPrediction, ...] = tuple(
            item.witness for item in successful if item.witness is not None
        )
        gates: list[GateResult] = []

        age = (evaluated_at - window.timestamp).total_seconds()
        if age < 0:
            gates.append(_gate("FRESHNESS", "INCONCLUSIVE", "CLOCK_SKEW"))
        elif age > self.config.freshness.maximum_evidence_age_seconds:
            gates.append(_gate("FRESHNESS", "INCONCLUSIVE", "STALE_EVIDENCE"))
        else:
            gates.append(_gate("FRESHNESS", "PASS", "EVIDENCE_FRESH"))

        expected = window.expected_state
        converged = (
            expected.observed_generation == expected.generation
            and expected.ready_replicas == expected.desired_replicas
        )
        identities_match = all(
            item.served_state is not None
            and item.served_state.identity == expected.identity
            and item.served_state.resource == expected.resource
            for item in successful
        )
        if not converged or (successful and not identities_match):
            gates.append(_gate("STATE", "FAIL", "STATE_MISMATCH"))
        elif not successful:
            gates.append(_gate("STATE", "INCONCLUSIVE", "NO_SUCCESSFUL_STATE_SAMPLE"))
        else:
            gates.append(_gate("STATE", "PASS", "STATE_MATCH"))

        required_offered = ceil(
            self.config.serving_window.minimum_offered_requests
            * duration
            / self.config.serving_window.duration_seconds
        )
        complete = len(observations) == window.offered_requests
        if duration <= 0 or window.offered_requests < required_offered:
            gates.append(_gate("WORKLOAD", "INCONCLUSIVE", "INSUFFICIENT_OFFERED_LOAD"))
        elif not complete:
            gates.append(_gate("WORKLOAD", "INCONCLUSIVE", "MISSING_REQUEST_OBSERVATIONS"))
        else:
            gates.append(_gate("WORKLOAD", "PASS", "WORKLOAD_SUFFICIENT"))

        error_rate: float | None = None
        if complete and window.offered_requests > 0:
            error_rate = (window.offered_requests - len(successful)) / window.offered_requests
            if error_rate > self.config.serving_window.maximum_error_rate:
                gates.append(_gate("ERRORS", "FAIL", "ERROR_RATE_EXCEEDED"))
            else:
                gates.append(_gate("ERRORS", "PASS", "ERROR_RATE_ACCEPTABLE"))
        else:
            gates.append(_gate("ERRORS", "INCONCLUSIVE", "ERROR_DENOMINATOR_INCOMPLETE"))

        p95_latency = (
            percentile((item.latency_ms for item in observations), 0.95) if observations else None
        )
        if p95_latency is None:
            gates.append(_gate("LATENCY", "INCONCLUSIVE", "NO_LATENCY_OBSERVATIONS"))
        elif p95_latency > self.config.serving_window.maximum_p95_latency_ms:
            gates.append(_gate("LATENCY", "FAIL", "P95_LATENCY_EXCEEDED"))
        else:
            gates.append(_gate("LATENCY", "PASS", "P95_LATENCY_ACCEPTABLE"))

        throughput = len(successful) / duration if duration > 0 else None
        if not complete:
            gates.append(_gate("THROUGHPUT", "INCONCLUSIVE", "THROUGHPUT_EVIDENCE_INCOMPLETE"))
        elif throughput is None or clean_throughput_rps <= 0:
            gates.append(_gate("THROUGHPUT", "INCONCLUSIVE", "THROUGHPUT_BASELINE_MISSING"))
        elif (
            throughput < clean_throughput_rps * self.config.serving_window.minimum_throughput_ratio
        ):
            gates.append(_gate("THROUGHPUT", "FAIL", "THROUGHPUT_DEGRADED"))
        else:
            gates.append(_gate("THROUGHPUT", "PASS", "THROUGHPUT_ACCEPTABLE"))

        quality = self.config.regression_quality
        regression = None
        if quality.calibration_status != "FROZEN":
            gates.append(_gate("QUALITY", "INCONCLUSIVE", "QUALITY_THRESHOLDS_NOT_FROZEN"))
        elif (
            len({item.example_id for item in predictions})
            < self.config.serving_window.minimum_distinct_witness_examples
        ):
            gates.append(_gate("QUALITY", "INCONCLUSIVE", "INSUFFICIENT_DISTINCT_WITNESSES"))
        else:
            try:
                regression = compute_regression_metrics(predictions)
                degradation = relative_mae_degradation(
                    regression.mae_seconds, clean_witness_mae_seconds
                )
                ceiling = quality.witness_mae_ceiling_seconds
                tolerance = quality.maximum_relative_mae_degradation
                if ceiling is None or tolerance is None:
                    gates.append(_gate("QUALITY", "INCONCLUSIVE", "QUALITY_THRESHOLDS_MISSING"))
                elif regression.mae_seconds > ceiling or degradation > tolerance:
                    gates.append(_gate("QUALITY", "FAIL", "REGRESSION_QUALITY_DEGRADED"))
                else:
                    gates.append(_gate("QUALITY", "PASS", "REGRESSION_QUALITY_ACCEPTABLE"))
            except ValueError:
                gates.append(_gate("QUALITY", "FAIL", "INVALID_REGRESSION_OUTPUT"))

        status = _overall(gates)
        return VerificationDecision(
            schema_version="1.0.0",
            record_type="VerificationDecision",
            record_id=f"verification-{stage.lower()}-{window.window_id}",
            context=window.context,
            timestamp=evaluated_at,
            source="independent-verifier",
            synthetic=window.synthetic,
            status=status,
            stage=stage,
            policy_version=self.config.policy_version,
            window_ids=(window.window_id,),
            gates=tuple(gates),
            measurements=VerificationMeasurements(
                offered_requests=window.offered_requests,
                observed_requests=len(observations),
                distinct_witness_examples=len({item.example_id for item in predictions}),
                error_rate=error_rate,
                p95_latency_ms=p95_latency,
                successful_throughput_rps=throughput,
                witness_mae_seconds=None if regression is None else regression.mae_seconds,
                clean_witness_mae_seconds=clean_witness_mae_seconds,
            ),
            reason_codes=(f"WINDOW_{status}",),
        )

    def evaluate_sustained(
        self,
        windows: tuple[ProbeWindow, ...],
        soak: ProbeWindow,
        *,
        evaluated_at: datetime,
        clean_witness_mae_seconds: float,
        clean_throughput_rps: float,
    ) -> VerificationDecision:
        required = self.config.sustained_recovery.required_passing_windows
        all_windows = (*windows, soak)
        ordered = all(
            left.ends_at <= right.starts_at
            for left, right in zip(all_windows, all_windows[1:], strict=False)
        )
        same_context = all(
            item.context == soak.context and item.resource == soak.resource for item in all_windows
        )
        decisions = tuple(
            self.evaluate_window(
                item,
                evaluated_at=item.timestamp,
                clean_witness_mae_seconds=clean_witness_mae_seconds,
                clean_throughput_rps=clean_throughput_rps,
                stage="SOAK" if item is soak else "WINDOW",
            )
            for item in all_windows
        )
        soak_duration = (soak.ends_at - soak.starts_at).total_seconds()
        final_age = (evaluated_at - soak.timestamp).total_seconds()
        if final_age < 0 or final_age > self.config.freshness.maximum_evidence_age_seconds:
            status: Decision = "INCONCLUSIVE"
            reason = "SUSTAINED_SUMMARY_STALE_OR_FUTURE"
        elif len(windows) != required or not ordered or not same_context:
            status = "INCONCLUSIVE"
            reason = "INVALID_SUSTAINED_WINDOW_SEQUENCE"
        elif soak_duration < self.config.sustained_recovery.soak_duration_seconds:
            status = "INCONCLUSIVE"
            reason = "SOAK_DURATION_INSUFFICIENT"
        elif any(item.status == "FAIL" for item in decisions):
            status = "FAIL"
            reason = "SUSTAINED_GATE_FAILED"
        elif any(item.status == "INCONCLUSIVE" for item in decisions):
            status = "INCONCLUSIVE"
            reason = "SUSTAINED_EVIDENCE_INCONCLUSIVE"
        else:
            status = "PASS"
            reason = "SUSTAINED_RECOVERY_PASS"

        summary_gate = _gate(
            "FRESHNESS",
            status,
            reason,
        )
        offered = sum(item.measurements.offered_requests for item in decisions)
        observed = sum(item.measurements.observed_requests for item in decisions)
        distinct = sum(item.measurements.distinct_witness_examples for item in decisions)
        return VerificationDecision(
            schema_version="1.0.0",
            record_type="VerificationDecision",
            record_id=f"verification-sustained-{soak.context.incident_id}",
            context=soak.context,
            timestamp=evaluated_at,
            source="independent-verifier",
            synthetic=soak.synthetic,
            status=status,
            stage="SUSTAINED",
            policy_version=self.config.policy_version,
            window_ids=tuple(item.window_id for item in all_windows),
            gates=(summary_gate,),
            measurements=VerificationMeasurements(
                offered_requests=offered,
                observed_requests=observed,
                distinct_witness_examples=distinct,
                error_rate=None,
                p95_latency_ms=None,
                successful_throughput_rps=None,
                witness_mae_seconds=None,
                clean_witness_mae_seconds=clean_witness_mae_seconds,
            ),
            reason_codes=(reason,),
        )
