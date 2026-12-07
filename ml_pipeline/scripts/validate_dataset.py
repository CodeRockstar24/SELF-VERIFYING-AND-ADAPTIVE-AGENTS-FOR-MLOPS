
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json

import duckdb
import pyarrow.parquet as pq


YEAR = 2025

BASE_DIR = Path(__file__).resolve().parents[1]
RAW_DIR = BASE_DIR / "data" / "raw"
MANIFEST_DIR = BASE_DIR / "manifests"

REPORT_PATH = MANIFEST_DIR / "dataset_validation_2025.json"

REQUIRED_COLUMNS = {
    "tpep_pickup_datetime",
    "tpep_dropoff_datetime",
    "PULocationID",
    "DOLocationID",
    "trip_distance",
}


def calculate_sha256(file_path):
    sha256 = hashlib.sha256()

    with file_path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            sha256.update(chunk)

    return sha256.hexdigest()


def validate_file(connection, file_path, month):
    print(f"\nValidating: {file_path.name}", flush=True)

    parquet_file = pq.ParquetFile(file_path)
    schema = parquet_file.schema_arrow

    columns = {
        field.name: str(field.type)
        for field in schema
    }

    missing_columns = REQUIRED_COLUMNS - set(columns)

    if missing_columns:
        raise ValueError(
            f"{file_path.name} missing columns: "
            f"{sorted(missing_columns)}"
        )

    metadata_rows = parquet_file.metadata.num_rows

    month_start = datetime(YEAR, month, 1)

    if month == 12:
        month_end = datetime(YEAR + 1, 1, 1)
    else:
        month_end = datetime(YEAR, month + 1, 1)

    result = connection.execute(
        """
        SELECT
            COUNT(*) AS total_rows,

            COUNT(*) FILTER (
                WHERE tpep_pickup_datetime IS NULL
            ) AS missing_pickup,

            COUNT(*) FILTER (
                WHERE tpep_dropoff_datetime IS NULL
            ) AS missing_dropoff,

            COUNT(*) FILTER (
                WHERE PULocationID IS NULL
            ) AS missing_pickup_location,

            COUNT(*) FILTER (
                WHERE DOLocationID IS NULL
            ) AS missing_dropoff_location,

            COUNT(*) FILTER (
                WHERE tpep_dropoff_datetime
                      <= tpep_pickup_datetime
            ) AS nonpositive_duration,

            COUNT(*) FILTER (
                WHERE tpep_pickup_datetime < ?
                   OR tpep_pickup_datetime >= ?
            ) AS pickup_outside_expected_month,

            COUNT(*) FILTER (
                WHERE trip_distance IS NULL
            ) AS missing_distance,

            COUNT(*) FILTER (
                WHERE trip_distance <= 0
            ) AS nonpositive_distance

        FROM read_parquet(?)
        """,
        [
            month_start,
            month_end,
            str(file_path),
        ],
    ).fetchone()

    metrics = {
        "total_rows": result[0],
        "missing_pickup": result[1],
        "missing_dropoff": result[2],
        "missing_pickup_location": result[3],
        "missing_dropoff_location": result[4],
        "nonpositive_duration": result[5],
        "pickup_outside_expected_month": result[6],
        "missing_distance": result[7],
        "nonpositive_distance": result[8],
    }

    if metadata_rows != metrics["total_rows"]:
        raise ValueError(
            f"Row count mismatch: {file_path.name}"
        )

    report = {
        "filename": file_path.name,
        "month": month,
        "size_bytes": file_path.stat().st_size,
        "sha256": calculate_sha256(file_path),
        "metadata_rows": metadata_rows,
        "schema": columns,
        "metrics": metrics,
    }

    for name, value in metrics.items():
        print(f"  {name}: {value:,}")

    print("  Metadata row count verified.")

    return report


def main():
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)

    connection = duckdb.connect()

    connection.execute("SET memory_limit = '2GB'")
    connection.execute("SET threads = 2")

    reports = []

    try:
        for month in range(1, 13):
            filename = (
                f"yellow_tripdata_{YEAR}-{month:02d}.parquet"
            )

            file_path = RAW_DIR / filename

            if not file_path.exists():
                raise FileNotFoundError(file_path)

            reports.append(
                validate_file(
                    connection,
                    file_path,
                    month,
                )
            )

    finally:
        connection.close()

    totals = {
        key: sum(
            report["metrics"][key]
            for report in reports
        )
        for key in reports[0]["metrics"]
    }

    reference_schema = reports[0]["schema"]

    schema_differences = []

    for report in reports[1:]:
        current_schema = report["schema"]

        added = sorted(
            set(current_schema) - set(reference_schema)
        )

        removed = sorted(
            set(reference_schema) - set(current_schema)
        )

        changed = {
            column: {
                "reference": reference_schema[column],
                "current": current_schema[column],
            }
            for column in (
                set(reference_schema) & set(current_schema)
            )
            if reference_schema[column]
            != current_schema[column]
        }

        if added or removed or changed:
            schema_differences.append({
                "filename": report["filename"],
                "added_columns": added,
                "removed_columns": removed,
                "changed_types": changed,
            })

    final_report = {
        "dataset": "NYC Yellow Taxi Trip Records",
        "year": YEAR,
        "validated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "files_validated": len(reports),
        "total_size_bytes": sum(
            report["size_bytes"]
            for report in reports
        ),
        "totals": totals,
        "schema_differences": schema_differences,
        "monthly_reports": reports,
    }

    with REPORT_PATH.open("w", encoding="utf-8") as file:
        json.dump(final_report, file, indent=4)

    print("\n" + "=" * 60)
    print("DATASET VALIDATION SUMMARY")
    print("=" * 60)

    print(f"Files validated: {len(reports)}")

    for name, value in totals.items():
        print(f"{name}: {value:,}")

    print(
        f"Files with schema differences: "
        f"{len(schema_differences)}"
    )

    print(f"Report saved to: {REPORT_PATH}")
    print("Dataset profiling completed successfully.")


if __name__ == "__main__":
    main()
