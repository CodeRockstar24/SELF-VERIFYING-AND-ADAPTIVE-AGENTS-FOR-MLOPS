"""Validate a JSONL episode file and emit exact aggregate metrics."""

import argparse
import json

from verimlops.evaluation.metrics import evaluate_episodes
from verimlops.evaluation.replay import load_episode_jsonl


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("episodes")
    parser.add_argument("--horizon-seconds", type=float, required=True)
    args = parser.parse_args()
    records = load_episode_jsonl(args.episodes)
    metrics = evaluate_episodes(records, horizon_seconds=args.horizon_seconds)
    print(json.dumps(metrics.to_dict(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
