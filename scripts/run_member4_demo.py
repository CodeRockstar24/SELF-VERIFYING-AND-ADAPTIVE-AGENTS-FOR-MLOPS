"""Run an explicitly recorded four-provider diagnosis/proposal demonstration."""

import argparse
import json
from pathlib import Path

from verimlops.agents.pipeline import run_agent_pipeline
from verimlops.agents.providers import RecordedProvider
from verimlops.contracts.examples import NOW, identity, incident


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", default="examples/member4/recorded_decisions.v1.json")
    parser.add_argument("--output", default="artifacts/member4/demo.json")
    args = parser.parse_args()

    records = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
    providers = tuple(
        RecordedProvider(
            provider_id=item["provider_id"],
            model_id=item["model_id"],
            response_text=json.dumps(item["decision"]),
        )
        for item in records
    )
    run = run_agent_pipeline(
        incident(), providers, approved_identity=identity("new_model"), evaluated_at=NOW
    )
    result = {
        "mode": "RECORDED_SYNTHETIC",
        "providers": [
            {
                "provider_id": item.provider_id,
                "model_id": item.model_id,
                "recorded": item.recorded,
            }
            for item in run.responses
        ],
        "aggregate": run.aggregate.model_dump(mode="json"),
        "diagnosis": run.diagnosis.model_dump(mode="json"),
        "proposal": run.proposal.model_dump(mode="json"),
    }
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    print(f"Recorded synthetic output written to {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
