"""Bind observed predictions to Kubernetes pod identity for the independent verifier."""

import hashlib
import json
import math
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic, sleep
from typing import Any, cast

import httpx

from verimlops.adapters.kubernetes_state import KubernetesState, kubectl
from verimlops.adapters.live_probes import LiveProbeSource
from verimlops.contracts.actions import ActionExecutionRecord, ActionProposal, StateSnapshot
from verimlops.contracts.common import EpisodeContext, Record
from verimlops.contracts.probes import (
    DatasetPartition,
    ProbeObservation,
    ProbeWindow,
    WitnessPrediction,
)
from verimlops.verification.engine import IndependentVerifier

JSON = dict[str, Any]


def utc_now() -> datetime:
    return datetime.now(UTC)


def read_json(path: Path) -> JSON:
    return cast(JSON, json.loads(path.read_text(encoding="utf-8")))


def write_record(path: Path, record: Record) -> None:
    path.write_text(record.model_dump_json(indent=2) + "\n", encoding="utf-8")


def timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value)


def ready_pod_uids(expected: StateSnapshot) -> set[str]:
    raw = kubectl(  # type: ignore[no-untyped-call]
        "get", "pods", "-l", "app=taxi-inference", "-o", "json"
    )
    pods: list[JSON] = json.loads(raw)["items"]
    return {
        pod["metadata"]["uid"]
        for pod in pods
        if not pod["metadata"].get("deletionTimestamp")
        and any(
            item.get("kind") == "ReplicaSet"
            and item.get("controller")
            and item["name"].startswith("taxi-inference-")
            for item in pod["metadata"].get("ownerReferences", [])
        )
        and len(pod.get("status", {}).get("containerStatuses", [])) == 1
        and pod["status"]["containerStatuses"][0].get("ready")
        and pod["status"]["containerStatuses"][0]["imageID"].endswith(
            expected.identity.image_digest
        )
    }


class StabilizingProbeState(KubernetesState):
    """Retry read-only service-view convergence without repeating or extending the repair."""

    def snapshot(self, context: EpisodeContext) -> StateSnapshot:
        deadline = monotonic() + 25
        while True:
            try:
                return super().snapshot(context)
            except httpx.HTTPStatusError as error:
                if error.response.status_code not in {502, 503, 504} or monotonic() >= deadline:
                    raise
            except httpx.RequestError:
                if monotonic() >= deadline:
                    raise
            sleep(1)


class VerifiedLiveProbeSource(LiveProbeSource):
    def witness_partition(self) -> DatasetPartition:
        digest = hashlib.sha256(self.workload_path.read_bytes()).hexdigest()
        dates = [timestamp(row["pickup_datetime"]).date() for row in self.workload["records"]]
        if any((day.year, day.month) != (2025, 10) for day in dates):
            raise ValueError("This local verifier expects the frozen October witness subset")
        return DatasetPartition(
            partition_id=f"part-{digest[:32]}",
            role="witness",
            manifest_digest=f"sha256:{digest}",
            starts_at=datetime(2025, 10, 1, tzinfo=UTC),
            ends_at=datetime(2025, 11, 1, tzinfo=UTC),
            row_count=len(dates),
            target="trip_duration",
            unit="seconds",
        )

    def collect_typed_window(
        self,
        context: EpisodeContext,
        expected: StateSnapshot,
        output: Path,
        name: str,
        duration: int,
        count: int,
        not_before: datetime,
    ) -> tuple[JSON, ProbeWindow]:
        if count > len(self.workload["records"]):
            raise ValueError("Formal verification requires a unique witness per request")
        pods_before = ready_pod_uids(expected)
        report: JSON = self.collect_window(  # type: ignore[no-untyped-call]
            context,
            expected,
            output,
            name=name,
            duration=duration,
            minimum_requests=count,
            not_before=not_before,
        )
        pods_after = ready_pod_uids(expected)
        raw = read_json(output / f"{name}_raw.json")
        window = self.make_probe_window(
            context, expected, report, raw, pods_before, pods_after, self.witness_partition()
        )
        write_record(output / f"{name}_typed.json", window)
        return report, window

    @staticmethod
    def make_probe_window(
        context: EpisodeContext,
        expected: StateSnapshot,
        report: JSON,
        raw: JSON,
        pods_before: set[str],
        pods_after: set[str],
        partition: DatasetPartition,
    ) -> ProbeWindow:
        summary = raw["summary"]
        before = StateSnapshot.model_validate_json(json.dumps(report["before_state"]))
        state_established = (
            report["gates"]["state_stable"]
            and report["gates"]["post_execution"]
            and pods_before == pods_after
            and len(pods_before) == expected.desired_replicas
            and before.identity == expected.identity
        )
        common = {
            "schema_version": "1.0.0",
            "context": context,
            "source": "independent-live-probes",
            "synthetic": False,
        }
        observations = []
        for item in raw["observations"]:
            started, ended = timestamp(item["started_at"]), timestamp(item["finished_at"])
            success = item["status"] == "SUCCESS"
            bound = (
                success
                and state_established
                and item.get("serving_pod_uid") in pods_before
                and item["model_digest"] == expected.identity.model_digest
                and item["feature_schema_digest"] == expected.identity.feature_schema_digest
            )
            observations.append(
                ProbeObservation(
                    **common,
                    record_type="ProbeObservation",
                    record_id=f"probe-{item['request_id']}",
                    timestamp=ended,
                    request_id=item["request_id"],
                    window_id=summary["window_id"],
                    resource=expected.resource,
                    started_at=started,
                    finished_at=ended,
                    latency_ms=(ended - started).total_seconds() * 1000,
                    status="MALFORMED" if success and not bound else item["status"],
                    served_state=before if bound else None,
                    witness=WitnessPrediction(
                        partition_id=partition.partition_id,
                        partition_role="witness",
                        example_id=item["example_id"],
                        target_seconds=item["target_seconds"],
                        predicted_seconds=item["predicted_seconds"] if bound else None,
                    ),
                )
            )
        return ProbeWindow(
            **common,
            record_type="ProbeWindow",
            record_id=f"window-{summary['window_id']}",
            timestamp=utc_now(),
            window_id=summary["window_id"],
            resource=expected.resource,
            starts_at=timestamp(summary["started_at"]),
            ends_at=timestamp(summary["finished_at"]),
            offered_requests=summary["offered_requests"],
            offered_rate_rps=summary["offered_rate_rps"],
            witness_partition=partition,
            expected_state=expected,
            observations=tuple(observations),
        )

    def collect_after_execution(
        self,
        execution: ActionExecutionRecord,
        proposal: ActionProposal,
        output_dir: str | Path,
        *,
        clean_witness_mae_seconds: float,
        clean_throughput_rps: float,
    ) -> JSON:
        if execution.status != "APPLIED" or execution.after_snapshot is None:
            raise ValueError("Verification requires an applied action and post-action identity")
        if execution.context != proposal.context or execution.proposal_id != proposal.record_id:
            raise ValueError("Verification input does not match the proposal")
        expected = execution.after_snapshot
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=False)
        windows, reports = [], []
        settings = self.config.serving_window
        sustained = self.config.sustained_recovery

        def count_for(span: int) -> int:
            return (
                math.ceil(settings.minimum_offered_requests * span / settings.duration_seconds) + 2
            )

        schedule = [
            (f"window_{i + 1}", settings.duration_seconds)
            for i in range(sustained.required_passing_windows)
        ]
        schedule.append(("soak", sustained.soak_duration_seconds))
        verifier = IndependentVerifier(self.config)
        for name, duration in schedule:
            report, window = self.collect_typed_window(
                execution.context,
                expected,
                output,
                name,
                duration,
                count_for(duration),
                execution.finished_at,
            )
            decision = verifier.evaluate_window(
                window,
                evaluated_at=utc_now(),
                clean_witness_mae_seconds=clean_witness_mae_seconds,
                clean_throughput_rps=clean_throughput_rps,
                stage="SOAK" if name == "soak" else "WINDOW",
            )
            write_record(output / f"{name}_decision.json", decision)
            report["independent_decision"] = decision.model_dump(mode="json")
            reports.append(report)
            windows.append(window)
        outcome = verifier.evaluate_sustained(
            tuple(windows[:-1]),
            windows[-1],
            evaluated_at=utc_now(),
            clean_witness_mae_seconds=clean_witness_mae_seconds,
            clean_throughput_rps=clean_throughput_rps,
        )
        write_record(output / "independent_verification.json", outcome)
        operational = all(
            report["operational_status"] == "PASS"
            and report["summary"]["successful_throughput_rps"]
            >= clean_throughput_rps * settings.minimum_throughput_ratio
            for report in reports
        )
        result = {
            "operational_status": "PASS" if operational else "FAIL",
            "formal_verification_status": outcome.status,
            "service_verified": operational and outcome.status == "PASS",
            "quality_calibration_status": self.config.regression_quality.calibration_status,
            "windows": [
                {
                    "name": report["name"],
                    **{
                        key: report["summary"][key]
                        for key in (
                            "offered_requests",
                            "successful_requests",
                            "error_rate",
                            "p95_latency_ms",
                            "mae_seconds",
                            "rmse_seconds",
                            "successful_throughput_rps",
                        )
                    },
                    "independent_status": report["independent_decision"]["status"],
                    "independent_gates": report["independent_decision"]["gates"],
                }
                for report in reports
            ],
        }
        (output / "verification_report.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8"
        )
        return result
