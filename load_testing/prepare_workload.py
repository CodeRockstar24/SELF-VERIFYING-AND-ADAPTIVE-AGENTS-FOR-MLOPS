
import argparse
import hashlib
import json

from pathlib import Path

import duckdb


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--witness", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--requests", type=int, default=300)
    parser.add_argument("--seed", type=int, default=101)

    args = parser.parse_args()

    if args.requests <= 0:
        raise ValueError("Request count must be positive")

    connection = duckdb.connect()

    connection.execute("SET memory_limit='512MB'")
    connection.execute("SET threads=2")

    rows = connection.execute("""
        SELECT DISTINCT
            pickup_datetime,
            pickup_location_id,
            trip_duration_seconds
        FROM read_parquet(?)
        ORDER BY
            hash(
                pickup_datetime,
                pickup_location_id,
                trip_duration_seconds,
                ?
            ),
            pickup_datetime,
            pickup_location_id,
            trip_duration_seconds
        LIMIT ?
    """, [
        args.witness,
        args.seed,
        args.requests,
    ]).fetchall()

    records = []

    for pickup, location, duration in rows:

        identity = (
            f"{pickup.isoformat()}|"
            f"{location}|{duration}"
        )

        example_id = hashlib.sha256(
            identity.encode("utf-8")
        ).hexdigest()

        records.append({
            "example_id": example_id,
            "pickup_datetime": pickup.isoformat(),
            "pickup_location_id": location,
            "target_seconds": duration,
        })

    if len(records) != args.requests:
        raise RuntimeError(
            "Insufficient distinct witness records"
        )

    output = Path(args.output)

    output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    output.write_text(
        json.dumps({
            "partition": "witness",
            "seed": args.seed,
            "records": records,
        }, indent=2),
        encoding="utf-8",
    )

    connection.close()

    print("WITNESS WORKLOAD PREPARATION")
    print("=" * 50)
    print(f"Seed: {args.seed}")
    print(f"Records: {len(records)}")
    print(f"Output: {output}")
    print("Workload preparation: PASS")


if __name__ == "__main__":
    main()
