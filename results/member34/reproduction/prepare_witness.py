"""Freeze the 402-trip October 2025 witness workload used in the local pilot."""

import hashlib
import json
from pathlib import Path

import duckdb


def main() -> None:
    private = Path("load_testing/private")
    source = private / "yellow_tripdata_2025-10.parquet"
    with duckdb.connect() as connection:
        rows = connection.execute(
            """
            WITH trips AS (
                SELECT DISTINCT tpep_pickup_datetime AS pickup, PULocationID AS location,
                    date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) AS duration
                FROM read_parquet(?)
                WHERE tpep_pickup_datetime >= TIMESTAMP '2025-10-01'
                    AND tpep_pickup_datetime < TIMESTAMP '2025-11-01'
                    AND PULocationID BETWEEN 1 AND 263
                    AND date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime)
                        BETWEEN 60 AND 7200
            )
            SELECT pickup, location, duration FROM trips
            ORDER BY hash(pickup, location, duration, 101), pickup, location, duration
            LIMIT 402
            """,
            [str(source)],
        ).fetchall()
    records = [
        {
            "example_id": hashlib.sha256(f"{pickup.isoformat()}|{location}|{duration}".encode()).hexdigest(),
            "pickup_datetime": pickup.isoformat(),
            "pickup_location_id": location,
            "target_seconds": duration,
        }
        for pickup, location, duration in rows
    ]
    if len({record["example_id"] for record in records}) != 402:
        raise ValueError("The witness workload must contain 402 unique trips")
    packet = {"partition": "witness", "seed": 101, "records": records}
    dest = private / "witness_seed101.json"
    dest.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")
    print(f"{len(records)} witness records saved to {dest}.")


if __name__ == "__main__":
    main()
