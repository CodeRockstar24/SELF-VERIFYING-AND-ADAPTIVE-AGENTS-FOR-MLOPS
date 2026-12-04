
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json

import duckdb


BASE_DIR = Path(__file__).resolve().parents[1]

PROCESSED_DIR = BASE_DIR / "data" / "processed"
PARTITION_DIR = PROCESSED_DIR / "partitions"
AUDIT_DIR = BASE_DIR / "data" / "restricted_audit"
MANIFEST_DIR = BASE_DIR / "manifests"
TEMP_DIR = BASE_DIR / "data" / "feature_temp"

INPUT_PATH = PROCESSED_DIR / "yellow_taxi_2025_clean.parquet"
REPORT_PATH = MANIFEST_DIR / "dataset_partitions_2025.json"

FEATURE_COLUMNS = [
    "pickup_hour",
    "pickup_day_of_week",
    "pickup_month",
    "pickup_location_id",
    "is_weekend",
]

TARGET_COLUMN = "trip_duration_seconds"

PARTITIONS = [
    ("training", "2025-01-01", "2025-09-01"),
    ("calibration", "2025-09-01", "2025-10-01"),
    ("witness", "2025-10-01", "2025-12-01"),
    ("audit", "2025-12-01", "2026-01-01"),
]


def calculate_sha256(file_path):
    sha256 = hashlib.sha256()

    with file_path.open("rb") as file:
        for chunk in iter(
            lambda: file.read(1024 * 1024), b""
        ):
            sha256.update(chunk)

    return sha256.hexdigest()


def main():
    for directory in [
        PARTITION_DIR,
        AUDIT_DIR,
        MANIFEST_DIR,
        TEMP_DIR,
    ]:
        directory.mkdir(parents=True, exist_ok=True)

    if not INPUT_PATH.is_file():
        raise FileNotFoundError(INPUT_PATH)

    cleaning_report = json.loads(
        (MANIFEST_DIR / "dataset_cleaning_2025.json")
        .read_text(encoding="utf-8")
    )

    print("Verifying cleaned dataset...", flush=True)

    source_hash = calculate_sha256(INPUT_PATH)

    if source_hash != cleaning_report["output"]["sha256"]:
        raise ValueError("Cleaned dataset checksum mismatch")

    expected_rows = cleaning_report["cleaned_rows"]

    connection = duckdb.connect()

    connection.execute(
        "SET memory_limit = '2GB'"
    ).fetchall()

    connection.execute(
        "SET threads = 1"
    ).fetchall()

    connection.execute(
        "SET preserve_insertion_order = false"
    ).fetchall()

    connection.execute(
        "SET temp_directory = ?",
        [str(TEMP_DIR)],
    ).fetchall()

    reports = []

    try:
        connection.read_parquet(
            str(INPUT_PATH)
        ).create_view(
            "clean_trips",
            replace=True,
        )

        actual_rows = connection.execute(
            "SELECT COUNT(*) FROM clean_trips"
        ).fetchall()[0][0]

        if actual_rows != expected_rows:
            raise ValueError("Cleaned row count mismatch")

        print(
            f"Verified cleaned records: {actual_rows:,}",
            flush=True,
        )

        print("Preparing model features...", flush=True)

        connection.execute(
            """
            CREATE OR REPLACE VIEW model_features AS
            SELECT
                tpep_pickup_datetime AS pickup_datetime,

                CAST(
                    EXTRACT(HOUR FROM tpep_pickup_datetime)
                    AS UTINYINT
                ) AS pickup_hour,

                CAST(
                    EXTRACT(ISODOW FROM tpep_pickup_datetime)
                    AS UTINYINT
                ) AS pickup_day_of_week,

                CAST(
                    EXTRACT(MONTH FROM tpep_pickup_datetime)
                    AS UTINYINT
                ) AS pickup_month,

                CAST(
                    PULocationID AS INTEGER
                ) AS pickup_location_id,

                CAST(
                    EXTRACT(ISODOW FROM tpep_pickup_datetime)
                    IN (6, 7)
                    AS UTINYINT
                ) AS is_weekend,

                CAST(
                    trip_duration_seconds AS DOUBLE
                ) AS trip_duration_seconds

            FROM clean_trips
            """
        ).fetchall()

        for role, start_date, end_date in PARTITIONS:

            print(
                f"\nPreparing partition: {role}",
                flush=True,
            )

            output_dir = (
                AUDIT_DIR if role == "audit"
                else PARTITION_DIR
            )

            output_path = output_dir / f"{role}.parquet"

            temporary_path = output_path.with_suffix(
                ".parquet.part"
            )

            temporary_path.unlink(missing_ok=True)

            connection.execute(
                """
                COPY (
                    SELECT *
                    FROM model_features
                    WHERE pickup_datetime >= CAST(? AS TIMESTAMP)
                      AND pickup_datetime < CAST(? AS TIMESTAMP)
                )
                TO ?
                (
                    FORMAT PARQUET,
                    COMPRESSION ZSTD
                )
                """,
                [
                    start_date,
                    end_date,
                    str(temporary_path),
                ],
            ).fetchall()

            row_count, invalid_rows = connection.execute(
                """
                SELECT
                    COUNT(*),
                    COUNT(*) FILTER (
                        WHERE pickup_datetime IS NULL
                           OR pickup_hour IS NULL
                           OR pickup_hour > 23
                           OR pickup_day_of_week IS NULL
                           OR pickup_day_of_week NOT BETWEEN 1 AND 7
                           OR pickup_month IS NULL
                           OR pickup_month NOT BETWEEN 1 AND 12
                           OR pickup_location_id IS NULL
                           OR is_weekend IS NULL
                           OR is_weekend NOT IN (0, 1)
                           OR trip_duration_seconds IS NULL
                           OR NOT isfinite(trip_duration_seconds)
                           OR trip_duration_seconds <= 0
                           OR pickup_datetime < CAST(? AS TIMESTAMP)
                           OR pickup_datetime >= CAST(? AS TIMESTAMP)
                    )
                FROM read_parquet(?)
                """,
                [
                    start_date,
                    end_date,
                    str(temporary_path),
                ],
            ).fetchall()[0]

            if row_count == 0:
                raise ValueError(
                    f"Empty partition: {role}"
                )

            if invalid_rows != 0:
                raise ValueError(
                    f"Invalid feature rows in {role}: "
                    f"{invalid_rows:,}"
                )

            temporary_path.replace(output_path)

            file_hash = calculate_sha256(output_path)

            reports.append({
                "role": role,
                "filename": output_path.name,
                "relative_path": str(
                    output_path.relative_to(BASE_DIR)
                ),
                "start_date_inclusive": start_date,
                "end_date_exclusive": end_date,
                "row_count": row_count,
                "size_bytes": output_path.stat().st_size,
                "sha256": file_hash,
                "invalid_feature_rows": invalid_rows,
            })

            print(f"  Records: {row_count:,}")
            print(f"  Invalid feature rows: {invalid_rows}")
            print(f"  SHA256: {file_hash}")
            print("  Partition completed.")

    finally:
        connection.close()

    partitioned_rows = sum(
        item["row_count"] for item in reports
    )

    if partitioned_rows != expected_rows:
        raise ValueError(
            "Partitioned row count does not match "
            "cleaned dataset"
        )

    feature_schema = {
        "features": [
            {"name": "pickup_hour", "type": "uint8"},
            {"name": "pickup_day_of_week", "type": "uint8"},
            {"name": "pickup_month", "type": "uint8"},
            {"name": "pickup_location_id", "type": "int32"},
            {"name": "is_weekend", "type": "uint8"},
        ],
        "target": {
            "name": TARGET_COLUMN,
            "type": "float64",
            "unit": "seconds",
        },
        "weekday_convention": "ISO Monday=1 Sunday=7",
        "timestamp_convention": "Source local wall-clock time",
    }

    schema_bytes = json.dumps(
        feature_schema,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    schema_digest = hashlib.sha256(
        schema_bytes
    ).hexdigest()

    report = {
        "dataset": "NYC Yellow Taxi Trip Records",
        "year": 2025,
        "created_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "source_sha256": source_hash,
        "feature_columns": FEATURE_COLUMNS,
        "feature_schema": feature_schema,
        "feature_schema_sha256": schema_digest,
        "target_column": TARGET_COLUMN,
        "target_unit": "seconds",
        "partition_strategy": "chronological",
        "sampling_applied": False,
        "total_cleaned_rows": expected_rows,
        "total_partitioned_rows": partitioned_rows,
        "partitions": reports,
    }

    with REPORT_PATH.open("w", encoding="utf-8") as file:
        json.dump(report, file, indent=4)

    print("\n" + "=" * 60)
    print("FEATURE ENGINEERING AND PARTITION SUMMARY")
    print("=" * 60)

    print(f"Model features: {len(FEATURE_COLUMNS)}")
    print(f"Target: {TARGET_COLUMN}")

    for item in reports:
        print(
            f"{item['role'].capitalize()}: "
            f"{item['row_count']:,} records"
        )

    print(f"\nTotal records: {partitioned_rows:,}")
    print("All cleaned records accounted for.")
    print(f"Feature schema SHA256: {schema_digest}")
    print(f"Report saved to: {REPORT_PATH}")
    print("Feature preparation completed successfully.")


if __name__ == "__main__":
    main()
