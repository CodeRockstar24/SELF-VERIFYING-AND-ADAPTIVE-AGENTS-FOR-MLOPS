"""Export deterministic JSON Schemas and explicitly synthetic examples."""

import json
from pathlib import Path

from verimlops.contracts.examples import (
    compensation,
    dataset,
    decision,
    diagnosis,
    episode,
    evidence,
    execution,
    incident,
    observation,
    outcome,
    probe_window,
    proposal,
    request,
    scenario,
    state,
    verification,
)
from verimlops.contracts.registry import CONTRACTS


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    schema_dir = root / "schemas" / "v1"
    for name, model in sorted(CONTRACTS.items()):
        write_json(schema_dir / f"{name}.schema.json", model.model_json_schema())
    examples = {
        "incident_bundle.synthetic.json": incident().model_dump(mode="json"),
        "evidence_reference.synthetic.json": evidence().model_dump(mode="json"),
        "ranked_diagnosis.synthetic.json": diagnosis().model_dump(mode="json"),
        "action_proposal.synthetic.json": proposal().model_dump(mode="json"),
        "policy_decision.synthetic.json": decision().model_dump(mode="json"),
        "execution_request.synthetic.json": request().model_dump(mode="json"),
        "state_snapshot.synthetic.json": state().model_dump(mode="json"),
        "action_execution.synthetic.json": execution().model_dump(mode="json"),
        "dataset_manifest.synthetic.json": dataset().model_dump(mode="json"),
        "probe_observation.synthetic.json": observation().model_dump(mode="json"),
        "probe_window.synthetic.json": probe_window().model_dump(mode="json"),
        "verification_decision.synthetic.json": verification().model_dump(mode="json"),
        "compensation_plan.synthetic.json": compensation().model_dump(mode="json"),
        "recovery_outcome.synthetic.json": outcome().model_dump(mode="json"),
        "experiment_scenario.synthetic.json": scenario().model_dump(mode="json"),
        "episode_result.synthetic.json": episode().model_dump(mode="json"),
    }
    for name, value in examples.items():
        write_json(root / "examples" / "contracts" / "v1" / name, value)
    print(f"Exported {len(CONTRACTS)} schemas and {len(examples)} synthetic examples.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
