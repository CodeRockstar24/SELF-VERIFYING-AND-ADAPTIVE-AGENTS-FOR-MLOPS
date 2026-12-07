
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import argparse
import hashlib
import json

from verimlops.contracts.common import (
    EpisodeContext,
    decode,
    fingerprint,
)
from verimlops.contracts.probes import (
    DatasetManifest,
    DatasetPartition,
)


BASE_DIR = Path(__file__).resolve().parents[1]
MANIFEST_DIR = BASE_DIR / "manifests"

SOURCE_PATH = (
    MANIFEST_DIR / "dataset_partitions_2025.json"
)

NYC_TIMEZONE = ZoneInfo("America/New_York")


def digest_json(value):
    canonical = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )

    return "sha256:" + hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()


def utc_boundary(date_string):
    return datetime.fromisoformat(
        date_string
    ).replace(
        tzinfo=NYC_TIMEZONE
    ).astimezone(timezone.utc)


def build_manifest(context):
    report = json.loads(
        SOURCE_PATH.read_text(encoding="utf-8")
    )

    partitions = []

    for item in report["partitions"]:

        partition_digest = digest_json({
            "dataset_sha256": report["source_sha256"],
            "feature_schema_sha256": (
                report["feature_schema_sha256"]
            ),
            "role": item["role"],
            "partition_sha256": item["sha256"],
            "row_count": item["row_count"],
            "start": item["start_date_inclusive"],
            "end": item["end_date_exclusive"],
        })

        partition_id = (
            "part-" + partition_digest.split(":")[1][:32]
        )

        partition = DatasetPartition(
            partition_id=partition_id,
            role=item["role"],
            manifest_digest=partition_digest,
            starts_at=utc_boundary(
                item["start_date_inclusive"]
            ),
            ends_at=utc_boundary(
                item["end_date_exclusive"]
            ),
            row_count=item["row_count"],
            target="trip_duration",
            unit="seconds",
        )

        partitions.append(partition)

    total_rows = sum(
        partition.row_count
        for partition in partitions
    )

    if total_rows != report["total_cleaned_rows"]:
        raise ValueError("Dataset row count mismatch")

    dataset_digest = digest_json({
        "source_sha256": report["source_sha256"],
        "feature_schema_sha256": (
            report["feature_schema_sha256"]
        ),
        "partitions": [
            partition.model_dump(mode="json")
            for partition in partitions
        ],
    })

    return DatasetManifest(
        schema_version="1.0.0",
        record_type="DatasetManifest",
        record_id="dataset-" + hashlib.sha256(
            (
                dataset_digest
                + fingerprint(context)
            ).encode("utf-8")
        ).hexdigest()[:32],
        context=context,
        timestamp=datetime.now(timezone.utc),
        source="member3-ml-pipeline",
        synthetic=False,
        dataset_digest=dataset_digest,
        partitions=tuple(partitions),
    )


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--incident-id", required=True)
    parser.add_argument("--scenario-id", required=True)
    parser.add_argument("--arm", required=True)
    parser.add_argument("--seed", required=True, type=int)

    args = parser.parse_args()

    context = EpisodeContext(
        incident_id=args.incident_id,
        scenario_id=args.scenario_id,
        experiment_arm=args.arm,
        workload_seed=args.seed,
    )

    manifest = build_manifest(context)

    payload = manifest.model_dump_json(indent=4)

    validated = decode(
        DatasetManifest,
        payload,
    )

    output_path = (
        MANIFEST_DIR / "dataset_manifest_v1.json"
    )

    output_path.write_text(
        payload,
        encoding="utf-8",
    )

    print("DATASET MANIFEST VERIFICATION")
    print("=" * 55)

    for partition in validated.partitions:
        print(f"\nRole: {partition.role}")
        print(f"Partition ID: {partition.partition_id}")
        print(f"Records: {partition.row_count:,}")
        print(f"Start: {partition.starts_at}")
        print(f"End: {partition.ends_at}")

    print("\nDataset digest:")
    print(validated.dataset_digest)

    print("\nTotal records:", sum(
        p.row_count for p in validated.partitions
    ))

    print(f"Manifest saved: {output_path}")
    print("Controller contract validation: PASS")


if __name__ == "__main__":
    main()
