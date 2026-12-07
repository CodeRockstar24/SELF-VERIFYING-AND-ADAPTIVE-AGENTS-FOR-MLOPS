
import argparse
import asyncio
import json
import math
import statistics
import time

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx


def utc_now():
    return datetime.now(timezone.utc).isoformat()


async def send_request(
    client,
    record,
    request_id,
    base_url,
):
    started_at = utc_now()
    started = time.perf_counter()

    observation = {
        "request_id": request_id,
        "example_id": record["example_id"],
        "target_seconds": record["target_seconds"],
        "started_at": started_at,
        "predicted_seconds": None,
        "model": None,
        "model_digest": None,
        "feature_schema_digest": None,
        "status": "ERROR",
    }

    try:
        response = await client.post(
            f"{base_url}/predict",
            headers={
                "X-Request-ID": request_id,
            },
            json={
                "pickup_datetime":
                    record["pickup_datetime"],
                "pickup_location_id":
                    record["pickup_location_id"],
            },
        )

        observation["http_status"] = (
            response.status_code
        )

        response.raise_for_status()

        try:
            result = response.json()

            prediction = float(
                result["trip_duration_seconds"]
            )

            if not math.isfinite(prediction):
                raise ValueError("Nonfinite prediction")

            if prediction <= 0:
                raise ValueError("Nonpositive prediction")

            if result["request_id"] != request_id:
                raise ValueError("Request ID mismatch")

            observation.update({
                "predicted_seconds": prediction,
                "model": result["model"],
                "model_digest": result["model_digest"],
                "feature_schema_digest":
                    result["feature_schema_digest"],
                "serving_pod_uid": result.get("serving_pod_uid"),
                "status": "SUCCESS",
            })

        except (ValueError, KeyError, TypeError):
            observation["status"] = "MALFORMED"
            observation["predicted_seconds"] = None

    except httpx.TimeoutException:
        observation["status"] = "TIMEOUT"

    except httpx.HTTPError:
        observation["status"] = "ERROR"

    finally:
        observation["finished_at"] = utc_now()

        observation["latency_ms"] = (
            time.perf_counter() - started
        ) * 1000

    return observation


async def run(args):
    workload = json.loads(
        Path(args.workload).read_text()
    )

    records = workload["records"]

    if not records or args.duration <= 0:
        raise ValueError("Invalid workload or duration")

    window_id = str(uuid4())

    interval = args.duration / len(records)

    print("INDEPENDENT WORKLOAD TEST")
    print("=" * 50)
    print(f"Window ID: {window_id}")
    print(f"Requests: {len(records)}")
    print(f"Duration: {args.duration} seconds")
    print(f"Offered rate: {1 / interval:.2f} requests/sec")

    tasks = []

    async with httpx.AsyncClient(
        timeout=5.0,
        limits=httpx.Limits(
            max_connections=30,
            max_keepalive_connections=20,
        ),
    ) as client:

        window_start = utc_now()
        started = time.perf_counter()

        for index, record in enumerate(records):

            scheduled = started + index * interval

            await asyncio.sleep(
                max(0, scheduled - time.perf_counter())
            )

            request_id = f"{window_id}-{index + 1}"

            tasks.append(
                asyncio.create_task(
                    send_request(
                        client,
                        record,
                        request_id,
                        args.url.rstrip("/"),
                    )
                )
            )

            if (index + 1) % 50 == 0:
                print(
                    f"Offered {index + 1}/"
                    f"{len(records)} requests",
                    flush=True,
                )

        await asyncio.sleep(
            max(
                0,
                started + args.duration
                - time.perf_counter(),
            )
        )

        observations = await asyncio.gather(*tasks)

        elapsed = time.perf_counter() - started
        window_end = utc_now()

    successful = [
        item for item in observations
        if item["status"] == "SUCCESS"
    ]

    errors = [
        abs(
            item["predicted_seconds"]
            - item["target_seconds"]
        )
        for item in successful
    ]

    latencies = sorted(
        item["latency_ms"]
        for item in observations
    )

    p95_index = math.ceil(
        len(latencies) * 0.95
    ) - 1

    counts = Counter(
        item["status"]
        for item in observations
    )

    summary = {
        "window_id": window_id,
        "started_at": window_start,
        "finished_at": window_end,
        "workload_seed": workload["seed"],
        "duration_seconds": elapsed,
        "offered_requests": len(records),
        "completed_observations": len(observations),
        "successful_requests": len(successful),
        "failed_requests":
            len(records) - len(successful),
        "status_counts": dict(counts),
        "error_rate":
            1 - len(successful) / len(records),
        "offered_rate_rps":
            len(records) / args.duration,
        "successful_throughput_rps":
            len(successful) / elapsed,
        "distinct_successful_witness_examples":
            len({
                item["example_id"]
                for item in successful
            }),
        "mean_latency_ms":
            statistics.mean(latencies),
        "p95_latency_ms":
            latencies[p95_index],
        "mae_seconds":
            statistics.mean(errors)
            if errors else None,
        "rmse_seconds":
            math.sqrt(
                statistics.mean(
                    error ** 2 for error in errors
                )
            ) if errors else None,
        "served_models": dict(Counter(
            item["model"]
            for item in successful
        )),
        "served_model_digests": dict(Counter(
            item["model_digest"]
            for item in successful
        )),
    }

    output = Path(args.output)

    output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    output.write_text(
        json.dumps({
            "summary": summary,
            "observations": observations,
        }, indent=2, allow_nan=False),
        encoding="utf-8",
    )

    print("\nWORKLOAD RESULTS")
    print("=" * 50)
    print(json.dumps(summary, indent=2))
    print(f"\nEvidence saved: {output}")


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--workload", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--duration", type=float, default=60)

    parser.add_argument(
        "--url",
        default="http://localhost:8000",
    )

    asyncio.run(parser.parse_args() and run(
        parser.parse_args()
    ))


if __name__ == "__main__":
    main()
