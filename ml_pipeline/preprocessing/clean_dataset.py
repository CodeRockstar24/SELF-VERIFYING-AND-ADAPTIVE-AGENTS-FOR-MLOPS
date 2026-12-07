
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json

import duckdb


BASE_DIR = Path(__file__).resolve().parents[1]

RAW_DIR = BASE_DIR / "data" / "raw"
PROCESSED_DIR = BASE_DIR / "data" / "processed"
MANIFEST_DIR = BASE_DIR / "manifests"
TEMP_DIR = BASE_DIR / "data" / "cleaning_temp"

OUTPUT_PATH = PROCESSED_DIR / "yellow_taxi_2025_clean.parquet"
REPORT_PATH = MANIFEST_DIR / "dataset_cleaning_2025.json"

EXPECTED_RAW_ROWS = 48_722_602


def calculate_sha256(file_path):
    sha256 = hashlib.sha256()

    with file_path.open("rb") as file:
        for chunk in iter(
            lambda: file.read(1024 * 1024), b""
        ):
            sha256.update(chunk)

    return sha256.hexdigest()


def main():
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)

    raw_files = [
        str(RAW_DIR / f"yellow_tripdata_2025-{month:02d}.parquet")
        for month in range(1, 13)
    ]

    for file_path in raw_files:
        if not Path(file_path).is_file():
            raise FileNotFoundError(file_path)

    integrity = json.loads(
        (MANIFEST_DIR / "dataset_integrity_2025.json")
        .read_text(encoding="utf-8")
    )

    expected_hashes = {
        item["filename"]: item["sha256"]
        for item in integrity["monthly_reports"]
    }

    print("Verifying source file checksums...", flush=True)

    for file_path in raw_files:
        path = Path(file_path)

        if calculate_sha256(path) != expected_hashes[path.name]:
            raise ValueError(f"Checksum mismatch: {path.name}")

    connection = duckdb.connect(
        str(TEMP_DIR / "cleaning.duckdb")
    )

    connection.execute("SET memory_limit = '2GB'")
    connection.execute("SET threads = 1")
    connection.execute("SET preserve_insertion_order = false")
    connection.execute(
        "SET temp_directory = '/workspace/data/cleaning_temp/spill'"
    )

    temporary_output = OUTPUT_PATH.with_suffix(".parquet.part")

    try:
        raw_relation = connection.read_parquet(raw_files)
        raw_relation.create_view("raw_trips", replace=True)

        raw_count = connection.execute(
            "SELECT COUNT(*) FROM raw_trips"
        ).fetchone()[0]

        if raw_count != EXPECTED_RAW_ROWS:
            raise ValueError(
                f"Unexpected raw row count: {raw_count:,}"
            )

        print(f"Original records: {raw_count:,}", flush=True)

        print("Applying cleaning rules...", flush=True)

        connection.execute(
            """
            CREATE OR REPLACE VIEW valid_trips AS
            SELECT *
            FROM raw_trips
            WHERE tpep_pickup_datetime IS NOT NULL
              AND tpep_dropoff_datetime IS NOT NULL
              AND PULocationID IS NOT NULL
              AND tpep_dropoff_datetime > tpep_pickup_datetime
              AND tpep_pickup_datetime >= TIMESTAMP '2025-01-01'
              AND tpep_pickup_datetime < TIMESTAMP '2026-01-01'
            """
        )

        valid_count = connection.execute(
            "SELECT COUNT(*) FROM valid_trips"
        ).fetchone()[0]

        invalid_count = raw_count - valid_count

        print(
            f"Invalid records removed: {invalid_count:,}",
            flush=True,
        )

        print("Checking existing cleaned records...", flush=True)

        existing_count = connection.execute(
            "SELECT COUNT(*) FROM clean_trips"
        ).fetchall()[0][0]

        if existing_count != 48_176_268:
            raise ValueError(
                f"Unexpected cleaned record count: {existing_count:,}"
            )

        print(
            f"Reusing {existing_count:,} cleaned records.",
            flush=True,
        )

        clean_count = connection.execute(
            "SELECT COUNT(*) FROM clean_trips"
        ).fetchone()[0]

        duplicate_count = valid_count - clean_count

        print(
            f"Duplicate records removed: {duplicate_count:,}",
            flush=True,
        )

        print("Calculating trip durations...", flush=True)

        connection.execute(
            """
            CREATE OR REPLACE VIEW prepared_trips AS
            SELECT *,
                epoch(
                    tpep_dropoff_datetime
                    - tpep_pickup_datetime
                ) AS trip_duration_seconds
            FROM clean_trips
            """
        )

        duration_stats = connection.execute(
            """
            SELECT
                MIN(trip_duration_seconds),
                MAX(trip_duration_seconds),
                AVG(trip_duration_seconds),
                approx_quantile(trip_duration_seconds, 0.50),
                approx_quantile(trip_duration_seconds, 0.95),
                approx_quantile(trip_duration_seconds, 0.99)
            FROM prepared_trips
            """
        ).fetchall()[0]

        print("Exporting cleaned dataset...", flush=True)

        connection.execute(
            """
            COPY (
                SELECT *
                FROM prepared_trips
            )
            TO ?
            (FORMAT PARQUET, COMPRESSION ZSTD)
            """,
            [str(temporary_output)],
        ).fetchall()

        exported_count = connection.execute(
            "SELECT COUNT(*) FROM read_parquet(?)",
            [str(temporary_output)],
        ).fetchone()[0]

        if exported_count != clean_count:
            raise ValueError("Exported row count mismatch")

        temporary_output.replace(OUTPUT_PATH)

        removed_count = raw_count - clean_count

        report = {
            "dataset": "NYC Yellow Taxi Trip Records",
            "year": 2025,
            "cleaned_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "source_checksums_verified": True,
            "original_rows": raw_count,
            "invalid_rows_removed": invalid_count,
            "duplicate_rows_removed": duplicate_count,
            "total_rows_removed": removed_count,
            "cleaned_rows": clean_count,
            "retention_percentage": (
                clean_count / raw_count * 100
            ),
            "cleaning_rules": [
                "Require non-null pickup timestamp",
                "Require non-null dropoff timestamp",
                "Require non-null pickup location",
                "Require positive trip duration",
                "Require pickup date within 2025",
                "Remove exact duplicates across all files",
                "Retain nonpositive trip distances",
                "No upper trip duration cutoff applied",
            ],
            "target": {
                "name": "trip_duration_seconds",
                "unit": "seconds",
                "minimum": duration_stats[0],
                "maximum": duration_stats[1],
                "mean": duration_stats[2],
                "approximate_median": duration_stats[3],
                "approximate_p95": duration_stats[4],
                "approximate_p99": duration_stats[5],
            },
            "output": {
                "filename": OUTPUT_PATH.name,
                "size_bytes": OUTPUT_PATH.stat().st_size,
                "sha256": calculate_sha256(OUTPUT_PATH),
            },
        }

        with REPORT_PATH.open("w", encoding="utf-8") as file:
            json.dump(report, file, indent=4)

        print("\n" + "=" * 60)
        print("DATA CLEANING SUMMARY")
        print("=" * 60)
        print(f"Original records: {raw_count:,}")
        print(f"Invalid records removed: {invalid_count:,}")
        print(f"Duplicate records removed: {duplicate_count:,}")
        print(f"Total records removed: {removed_count:,}")
        print(f"Cleaned records: {clean_count:,}")
        print(
            f"Data retained: "
            f"{report['retention_percentage']:.4f}%"
        )

        print("\nTRIP DURATION STATISTICS")
        print(f"Minimum: {duration_stats[0]:,.2f} seconds")
        print(f"Maximum: {duration_stats[1]:,.2f} seconds")
        print(f"Mean: {duration_stats[2]:,.2f} seconds")
        print(f"Median: {duration_stats[3]:,.2f} seconds")
        print(f"P95: {duration_stats[4]:,.2f} seconds")
        print(f"P99: {duration_stats[5]:,.2f} seconds")

        print(f"\nDataset saved to: {OUTPUT_PATH}")
        print(f"Report saved to: {REPORT_PATH}")
        print("Data cleaning completed successfully.")

    finally:
        connection.close()
        temporary_output.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
