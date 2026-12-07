
"""Independent live recovery workload collection."""

import hashlib
import json
import math
import subprocess
import sys

from datetime import datetime, timezone
from pathlib import Path

from verimlops.adapters.kubernetes_state import (
    KubernetesState,
)

from verimlops.contracts.actions import (
    ActionExecutionRecord,
    desired_identity,
)

from verimlops.verification.config import (
    load_verification_config,
)


def utc_now():
    return datetime.now(timezone.utc)


def parse_time(value):
    return datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )


def sha256_file(path):
    digest = hashlib.sha256()

    with Path(path).open("rb") as stream:
        for block in iter(
            lambda: stream.read(1024 * 1024),
            b"",
        ):
            digest.update(block)

    return "sha256:" + digest.hexdigest()


def save_json(path, value):
    Path(path).write_text(
        json.dumps(
            value,
            indent=2,
            allow_nan=False,
        ),
        encoding="utf-8",
    )


class LiveProbeSource:

    def __init__(
        self,
        state=None,
        *,
        base_url="http://127.0.0.1:8000",
        workload_path=(
            "load_testing/private/witness_seed101.json"
        ),
        manifest_path=(
            "ml_pipeline/manifests/"
            "dataset_partitions_2025.json"
        ),
        config_path="configs/verification.v1.yaml",
        runner_path="load_testing/run_workload.py",
    ):
        self.state = state or KubernetesState(
            base_url=base_url
        )

        self.base_url = base_url
        self.workload_path = Path(workload_path)
        self.manifest_path = Path(manifest_path)
        self.runner_path = Path(runner_path)

        self.config = load_verification_config(
            config_path
        )

        self.workload = json.loads(
            self.workload_path.read_text()
        )

        self.manifest = json.loads(
            self.manifest_path.read_text()
        )

        self.witness = next(
            partition
            for partition in self.manifest["partitions"]
            if partition["role"] == "witness"
        )

        self.validate_workload()

    def validate_workload(self):
        records = self.workload["records"]

        if not records:
            raise ValueError("Empty witness workload")

        start = self.witness["start_date_inclusive"]
        end = self.witness["end_date_exclusive"]

        for record in records:
            pickup_date = record[
                "pickup_datetime"
            ][:10]

            if not start <= pickup_date < end:
                raise ValueError(
                    "Record outside witness partition"
                )

            target = float(record["target_seconds"])

            if not math.isfinite(target) or target <= 0:
                raise ValueError(
                    "Invalid witness target"
                )

    def collect_window(
        self,
        context,
        expected_state,
        output_dir,
        *,
        name,
        duration,
        minimum_requests,
        not_before,
    ):
        if duration <= 0:
            raise ValueError("Invalid duration")

        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)

        before = self.state.snapshot(context)

        if before.identity != expected_state.identity:
            raise RuntimeError(
                "Unexpected state before probe"
            )

        records = self.workload["records"]

        selected = [
            records[index % len(records)]
            for index in range(minimum_requests)
        ]

        workload_file = output / f"{name}_workload.json"
        results_file = output / f"{name}_raw.json"

        save_json(
            workload_file,
            {
                **self.workload,
                "records": selected,
            },
        )

        subprocess.run(
            [
                sys.executable,
                str(self.runner_path),
                "--workload",
                str(workload_file),
                "--output",
                str(results_file),
                "--duration",
                str(duration),
                "--url",
                self.base_url,
            ],
            check=True,
            timeout=duration + 90,
        )

        raw = json.loads(results_file.read_text())

        after = self.state.snapshot(context)

        summary = raw["summary"]
        observations = raw["observations"]

        starts_at = parse_time(
            summary["started_at"]
        )

        ends_at = parse_time(
            summary["finished_at"]
        )

        successful = [
            item
            for item in observations
            if item["status"] == "SUCCESS"
        ]

        response_identity_matches = bool(successful) and all(
            item["model_digest"]
            == expected_state.identity.model_digest
            and item["feature_schema_digest"]
            == expected_state.identity.feature_schema_digest
            for item in successful
        )

        stable_state = (
            before.identity == after.identity
            and after.identity == expected_state.identity
            and before.resource_version
            == after.resource_version
            and before.generation == after.generation
            and after.ready_replicas
            == after.desired_replicas
            and after.observed_generation
            == after.generation
        )

        config = self.config.serving_window

        request_ids = [
            item["request_id"]
            for item in observations
        ]

        complete = (
            len(observations)
            == summary["offered_requests"]
            and len(request_ids)
            == len(set(request_ids))
        )

        gates = {
            "post_execution": starts_at >= not_before,
            "valid_window": ends_at > starts_at,
            "minimum_duration": (
                ends_at - starts_at
            ).total_seconds() >= duration,
            "state_stable": stable_state,
            "response_identity_matches":
                response_identity_matches,
            "complete_observations": complete,
            "minimum_offered_requests": (
                summary["offered_requests"]
                >= minimum_requests
            ),
            "error_rate": (
                summary["error_rate"]
                <= config.maximum_error_rate
            ),
            "latency": (
                summary["p95_latency_ms"]
                <= config.maximum_p95_latency_ms
            ),
            "distinct_witness_examples": (
                summary[
                    "distinct_successful_witness_examples"
                ]
                >= config.minimum_distinct_witness_examples
            ),
        }

        report = {
            "window_id": summary["window_id"],
            "name": name,
            "context": context.model_dump(mode="json"),
            "synthetic": False,
            "summary": summary,
            "before_state": before.model_dump(
                mode="json"
            ),
            "after_state": after.model_dump(
                mode="json"
            ),
            "gates": gates,
            "operational_status": (
                "PASS" if all(gates.values())
                else "FAIL"
            ),
            "formal_verification_status":
                "INCONCLUSIVE",
            "limitations": [
                "Full per-response state identity "
                "is unavailable.",
                "Kubernetes state is sampled at "
                "window boundaries.",
                "Formal independent verification "
                "has not been established.",
            ],
            "raw_evidence_digest": sha256_file(
                results_file
            ),
            "workload_digest": sha256_file(
                workload_file
            ),
            "manifest_digest": sha256_file(
                self.manifest_path
            ),
            "collected_at": utc_now().isoformat(),
        }

        save_json(
            output / f"{name}_report.json",
            report,
        )

        return report

    def collect_after_execution(
        self,
        execution: ActionExecutionRecord,
        proposal,
        output_dir,
        *,
        clean_witness_mae_seconds,
        clean_throughput_rps,
    ):
        if execution.synthetic or proposal.synthetic:
            raise ValueError(
                "Live collection requires real records"
            )

        if execution.status != "APPLIED":
            raise ValueError(
                "Recovery action was not applied"
            )

        if execution.after_snapshot is None:
            raise ValueError(
                "Missing post-execution snapshot"
            )

        if (
            execution.context != proposal.context
            or execution.action_id != proposal.action_id
            or execution.proposal_id != proposal.record_id
        ):
            raise ValueError(
                "Execution and proposal mismatch"
            )

        expected = execution.after_snapshot

        if expected.identity != desired_identity(
            proposal.action
        ):
            raise ValueError(
                "Recovery identity mismatch"
            )

        if (
            not math.isfinite(clean_throughput_rps)
            or clean_throughput_rps <= 0
            or not math.isfinite(
                clean_witness_mae_seconds
            )
            or clean_witness_mae_seconds <= 0
        ):
            raise ValueError("Invalid clean baseline")

        if self.workload["seed"] != (
            execution.context.workload_seed
        ):
            raise ValueError("Workload seed mismatch")

        output = Path(output_dir)

        output.mkdir(
            parents=True,
            exist_ok=False,
        )

        config = self.config.serving_window
        sustained = self.config.sustained_recovery

        window_requests = max(
            config.minimum_offered_requests,
            math.ceil(5.0 * config.duration_seconds),
        )

        reports = []

        for index in range(
            sustained.required_passing_windows
        ):
            report = self.collect_window(
                execution.context,
                expected,
                output,
                name=f"window_{index + 1}",
                duration=config.duration_seconds,
                minimum_requests=(
                    config.minimum_offered_requests
                ),
                not_before=execution.finished_at,
            )

            reports.append(report)

        soak_requests = math.ceil(
            config.minimum_offered_requests
            * sustained.soak_duration_seconds
            / config.duration_seconds
        )

        reports.append(
            self.collect_window(
                execution.context,
                expected,
                output,
                name="soak",
                duration=sustained.soak_duration_seconds,
                minimum_requests=soak_requests,
                not_before=execution.finished_at,
            )
        )

        quality = self.config.regression_quality

        for report in reports:
            summary = report["summary"]

            throughput_pass = (
                summary["successful_throughput_rps"]
                >= clean_throughput_rps
                * config.minimum_throughput_ratio
            )

            report["gates"]["throughput"] = (
                throughput_pass
            )

            report["operational_status"] = (
                "PASS"
                if all(report["gates"].values())
                else "FAIL"
            )

            mae = summary["mae_seconds"]

            report["quality_status"] = "INCONCLUSIVE"

            if (
                quality.calibration_status == "FROZEN"
                and mae is not None
                and summary[
                    "distinct_successful_witness_examples"
                ] >= config.minimum_distinct_witness_examples
            ):
                degradation = (
                    mae - clean_witness_mae_seconds
                ) / clean_witness_mae_seconds

                report["quality_status"] = (
                    "PASS"
                    if (
                        mae
                        <= quality.witness_mae_ceiling_seconds
                        and degradation
                        <= quality.maximum_relative_mae_degradation
                    )
                    else "FAIL"
                )

            save_json(
                output / f"{report['name']}_report.json",
                report,
            )

        ordered = all(
            parse_time(left["summary"]["finished_at"])
            <= parse_time(right["summary"]["started_at"])
            for left, right in zip(
                reports,
                reports[1:],
            )
        )

        operational_pass = ordered and all(
            report["operational_status"] == "PASS"
            for report in reports
        )

        final = {
            "incident_id": execution.context.incident_id,
            "action_id": execution.action_id,
            "execution_status": execution.status,
            "synthetic": False,
            "ordered_windows": ordered,
            "operational_status": (
                "PASS" if operational_pass else "FAIL"
            ),
            "formal_verification_status": (
                "FAIL"
                if not operational_pass or any(
                    report["quality_status"] == "FAIL"
                    for report in reports
                )
                else "INCONCLUSIVE"
            ),
            "service_verified": False,
            "clean_witness_mae_seconds":
                clean_witness_mae_seconds,
            "clean_throughput_rps":
                clean_throughput_rps,
            "quality_calibration_status":
                quality.calibration_status,
            "windows": reports,
            "completed_at": utc_now().isoformat(),
        }

        save_json(
            output / "verification_report.json",
            final,
        )

        return final
