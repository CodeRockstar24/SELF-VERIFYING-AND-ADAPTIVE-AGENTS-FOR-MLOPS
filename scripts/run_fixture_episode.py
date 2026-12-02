"""Write one explicitly synthetic episode for local replay testing."""

import argparse
from pathlib import Path

from verimlops.contracts.examples import episode


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="artifacts/fixture/episodes.jsonl")
    args = parser.parse_args()
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(episode().model_dump_json() + "\n", encoding="utf-8")
    print(f"Wrote one explicitly synthetic episode to {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
