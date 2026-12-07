"""Evaluate the restored local service on a separate December 2025 sample."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import duckdb
from run_three_fault_pilot import base_url, baseline_root, fault_marker, now, private, read_json

from verimlops.adapters.verified_live_probes import StabilizingProbeState, ready_pod_uids
from verimlops.contracts.actions import StateSnapshot
from verimlops.contracts.common import decode
from verimlops.contracts.experiments import FinalAudit
from verimlops.verification.config import load_verification_config

AUDIT_SEED = 202512
AUDIT_TRIPS = 402


def sha256(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def sample_trips(source):
    with duckdb.connect() as connection:
        rows = connection.execute(
            """
            WITH trips AS (
                SELECT DISTINCT tpep_pickup_datetime AS pickup, PULocationID AS location,
                    date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) AS duration
                FROM read_parquet(?)
                WHERE tpep_pickup_datetime >= TIMESTAMP '2025-12-01'
                  AND tpep_pickup_datetime < TIMESTAMP '2026-01-01'
                  AND PULocationID BETWEEN 1 AND 263
                  AND date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime)
                      BETWEEN 60 AND 7200
            )
            SELECT pickup, location, duration FROM trips
            ORDER BY hash(pickup, location, duration, ?), pickup, location, duration
            LIMIT ?
            """,
            [str(source), AUDIT_SEED, AUDIT_TRIPS],
        ).fetchall()
    records = [{
        "example_id": sha256(f"{pickup.isoformat()}|{location}|{duration}".encode())[7:],
        "pickup_datetime": pickup.isoformat(), "pickup_location_id": location,
        "target_seconds": duration,
    } for pickup, location, duration in rows]
    if len({record["example_id"] for record in records}) != AUDIT_TRIPS:
        raise ValueError("The audit needs 402 unique trips")
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episode-results", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = args.episode_results.read_bytes()
    if len(manifest.splitlines()) != 15 or fault_marker.exists():
        raise RuntimeError("Complete the matrix and reset the service before the independent audit")
    data_path = private / "yellow_tripdata_2025-12.parquet"
    sample = sample_trips(data_path)
    healthy = decode(StateSnapshot, (baseline_root / "healthy_snapshot.json").read_bytes())
    settings = load_verification_config(baseline_root / "verification.frozen.yaml")
    uid = uuid4().hex[:16]
    context = healthy.context.model_copy(update={
        "incident_id": f"audit-{uid}", "scenario_id": "held-out-december",
        "experiment_arm": "B0", "workload_seed": AUDIT_SEED,
    })
    state = StabilizingProbeState(base_url=base_url)
    before = state.snapshot(context)
    pods_before = ready_pod_uids(before)
    if before.identity != healthy.identity or len(pods_before) != before.desired_replicas:
        raise RuntimeError("The audit requires the approved clean deployment")
    directory = private / f"audit-{uid}"
    directory.mkdir()
    workload, raw = directory / "workload.json", directory / "raw.json"
    workload.write_text(json.dumps({
        "partition": "audit", "seed": AUDIT_SEED, "records": sample,
    }), encoding="utf-8")
    subprocess.run([
        sys.executable, "load_testing/run_workload.py", "--workload", str(workload),
        "--output", str(raw), "--duration", "120", "--url", base_url,
    ], check=True)
    after = state.snapshot(context)
    payload = read_json(raw)
    summary = payload["summary"]
    measurements = [item for item in payload["observations"] if item["status"] == "SUCCESS"]
    bound_identity = (
        before.identity == after.identity == healthy.identity
        and before.generation == after.generation
        and pods_before == ready_pod_uids(after)
        and all(item.get("serving_pod_uid") in pods_before
                and item["model_digest"] == healthy.identity.model_digest
                and item["feature_schema_digest"] == healthy.identity.feature_schema_digest
                for item in measurements)
    )
    ceiling = settings.regression_quality.witness_mae_ceiling_seconds
    checks = {
        "AUDIT_SERVING_IDENTITY": bound_identity,
        "AUDIT_WITNESS_COVERAGE": len(measurements) == AUDIT_TRIPS,
        "AUDIT_LATENCY": (
            summary["p95_latency_ms"] <= settings.serving_window.maximum_p95_latency_ms
        ),
        "AUDIT_QUALITY": summary["mae_seconds"] is not None
        and summary["mae_seconds"] <= ceiling,
    }
    passed = all(checks.values())
    audit = FinalAudit(
        schema_version="1.0.0", record_type="FinalAudit", record_id=f"final-audit-{uid}",
        context=context, timestamp=now(), source="independent-evaluator", synthetic=False,
        partition_id=f"audit-{sha256(workload.read_bytes())[7:39]}",
        fault_manifest_digest=sha256(manifest), status="PASS" if passed else "FAIL",
        mae_seconds=summary["mae_seconds"],
        reason_codes=tuple(f"{key}_{'PASS' if value else 'FAIL'}" for key, value in checks.items()),
    )
    args.output.write_text(json.dumps({
        "audit": audit.model_dump(mode="json"), "offered_requests": summary["offered_requests"],
        "successful_requests": summary["successful_requests"],
        "rmse_seconds": summary["rmse_seconds"], "p95_latency_ms": summary["p95_latency_ms"],
        "mae_ceiling_seconds": ceiling, "raw_parquet_sha256": sha256(data_path.read_bytes()),
    }, indent=2) + "\n", encoding="utf-8")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
