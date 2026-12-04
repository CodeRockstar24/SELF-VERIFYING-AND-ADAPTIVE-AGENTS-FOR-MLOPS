
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json

import duckdb


BASE_DIR = Path(__file__).resolve().parents[1]
RAW_DIR = BASE_DIR / "data" / "raw"
MANIFEST_DIR = BASE_DIR / "manifests"
TEMP_DIR = BASE_DIR / "data" / "validation_temp"

REPORT_PATH = (
    MANIFEST_DIR / "dataset_integrity_2025.json"
)

EXPECTED_HASHES = {
    "01": "9af277e4c0d3f9deb30644da822981e1e7df6af58313170fd3aa8a474485488a",
    "02": "037cba555a73663f3a51a2c27816e40e3feb364769942bdf122b9da31e377bd3",
    "03": "20c4b77cce457b7cfdae77c5069ca7dc91c167f876a41467f4502ab69487a186",
    "04": "6f98938de9380a3f85600533816f0dc0e6d9b5b210e485d623952bac599bbe28",
    "05": "7ef46bcd0fceee7f8c0bb38a532be05bceefabb512d4bb0b32a7727dd862b15c",
    "06": "1bea7f5b09c744414451fa7fef09fbc5a393ffb1621c859be6ba0df23a14e1b6",
    "07": "1efa6a0458dc60341f7f81dcbb5015af731f42d1a109f4e0d594dd46970fd4ef",
    "08": "b982ace703e3564d92e94edae5ec93515f4f1fb07a5b95e7404c32464c1a6a89",
    "09": "cd39b9901f01d1fd752d45cbaec91ee5f68c4dddf9e261e938c1dbab404644c7",
    "10": "e1f63caf331bc6230d9c6f757cb88e55fdc2bddde185fb414d2c947abdc773c3",
    "11": "2cf2f3127f96d4d5dea30f8afe05119cf8e4ba57bd9e60b789d3f296fc8459ab",
    "12": "eaba7ff61ebb6453fc6f673fda43d621380307f869b768b124992e8486c785e1",
}


def calculate_sha256(file_path):
    sha256 = hashlib.sha256()

    with file_path.open("rb") as file:
        for chunk in iter(
            lambda: file.read(1024 * 1024), b""
        ):
            sha256.update(chunk)

    return sha256.hexdigest()


def main():
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)

    connection = duckdb.connect()

    connection.execute("SET memory_limit = '1GB'")
    connection.execute("SET threads = 2")
    connection.execute(
        "SET preserve_insertion_order = false"
    )
    connection.execute(
        "SET temp_directory = '/workspace/data/validation_temp'"
    )

    reports = []

    try:
        for month, expected_hash in EXPECTED_HASHES.items():
            filename = (
                f"yellow_tripdata_2025-{month}.parquet"
            )

            file_path = RAW_DIR / filename

            print(f"\nChecking: {filename}", flush=True)

            actual_hash = calculate_sha256(file_path)

            if actual_hash != expected_hash:
                raise ValueError(
                    f"SHA256 mismatch: {filename}"
                )

            print("  SHA256: PASS", flush=True)

            total_rows = connection.execute(
                """
                SELECT COUNT(*)
                FROM read_parquet(?)
                """,
                [str(file_path)],
            ).fetchone()[0]

            distinct_rows = connection.execute(
                """
                SELECT COUNT(*)
                FROM (
                    SELECT DISTINCT *
                    FROM read_parquet(?)
                )
                """,
                [str(file_path)],
            ).fetchone()[0]

            duplicate_rows = total_rows - distinct_rows

            print(f"  Total rows: {total_rows:,}")
            print(f"  Distinct rows: {distinct_rows:,}")
            print(f"  Duplicate rows: {duplicate_rows:,}")

            reports.append({
                "filename": filename,
                "sha256": actual_hash,
                "checksum_verified": True,
                "total_rows": total_rows,
                "distinct_rows": distinct_rows,
                "duplicate_rows": duplicate_rows,
            })

    finally:
        connection.close()

    report = {
        "dataset": "NYC Yellow Taxi Trip Records",
        "year": 2025,
        "verified_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "files_verified": len(reports),
        "all_checksums_verified": True,
        "duplicate_detection_scope": "within_each_monthly_file",
        "total_rows": sum(
            item["total_rows"] for item in reports
        ),
        "total_within_file_duplicate_rows": sum(
            item["duplicate_rows"] for item in reports
        ),
        "monthly_reports": reports,
    }

    with REPORT_PATH.open("w", encoding="utf-8") as file:
        json.dump(report, file, indent=4)

    print("\n" + "=" * 60)
    print("DATASET INTEGRITY SUMMARY")
    print("=" * 60)
    print(f"Files verified: {len(reports)}")
    print("All SHA256 checksums: PASS")
    print(f"Total rows: {report['total_rows']:,}")
    print(
        "Within-file duplicate rows: "
        f"{report['total_within_file_duplicate_rows']:,}"
    )
    print(f"Report saved to: {REPORT_PATH}")


if __name__ == "__main__":
    main()
