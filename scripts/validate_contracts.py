"""Validate exported schemas/examples and deterministic regeneration."""

import json
from pathlib import Path

import yaml

from verimlops.contracts.actions import (
    ACTION_TYPES,
    ActionExecutionRecord,
    ActionProposal,
    ExecutionRequest,
    PolicyDecision,
    StateSnapshot,
)
from verimlops.contracts.common import Record, decode
from verimlops.contracts.experiments import EpisodeResult, ExperimentScenario
from verimlops.contracts.incidents import EvidenceReference, IncidentBundle, RankedDiagnosis
from verimlops.contracts.outcomes import CompensationPlan, RecoveryOutcome, VerificationDecision
from verimlops.contracts.probes import DatasetManifest, ProbeObservation, ProbeWindow
from verimlops.contracts.registry import CONTRACTS
from verimlops.controller.policy import load_policy_config
from verimlops.verification.config import load_verification_config


def canonical(value: object) -> str:
    return json.dumps(value, indent=2, sort_keys=True) + "\n"


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    schema_dir = root / "schemas" / "v1"
    errors: list[str] = []
    for name, model in sorted(CONTRACTS.items()):
        path = schema_dir / f"{name}.schema.json"
        if not path.is_file():
            errors.append(f"Missing schema: {path.name}")
            continue
        if path.read_text(encoding="utf-8") != canonical(model.model_json_schema()):
            errors.append(f"Stale schema: {path.name}")
    examples: list[tuple[str, type[Record]]] = [
        ("incident_bundle.synthetic.json", IncidentBundle),
        ("evidence_reference.synthetic.json", EvidenceReference),
        ("ranked_diagnosis.synthetic.json", RankedDiagnosis),
        ("action_proposal.synthetic.json", ActionProposal),
        ("policy_decision.synthetic.json", PolicyDecision),
        ("execution_request.synthetic.json", ExecutionRequest),
        ("state_snapshot.synthetic.json", StateSnapshot),
        ("action_execution.synthetic.json", ActionExecutionRecord),
        ("dataset_manifest.synthetic.json", DatasetManifest),
        ("probe_observation.synthetic.json", ProbeObservation),
        ("probe_window.synthetic.json", ProbeWindow),
        ("verification_decision.synthetic.json", VerificationDecision),
        ("compensation_plan.synthetic.json", CompensationPlan),
        ("recovery_outcome.synthetic.json", RecoveryOutcome),
        ("experiment_scenario.synthetic.json", ExperimentScenario),
        ("episode_result.synthetic.json", EpisodeResult),
    ]
    for name, model in examples:
        path = root / "examples" / "contracts" / "v1" / name
        try:
            record = decode(model, path.read_bytes())
            if not record.synthetic:
                errors.append(f"Example is not marked synthetic: {name}")
        except (OSError, ValueError) as exc:
            errors.append(f"Invalid example {name}: {exc}")
    vocabulary_path = root / "configs" / "action_vocabulary.v1.yaml"
    vocabulary = yaml.safe_load(vocabulary_path.read_text(encoding="utf-8"))
    if tuple(vocabulary.get("actions", ())) != ACTION_TYPES:
        errors.append("Action vocabulary config differs from the Python contract")
    boundary = vocabulary.get("executor_boundary", {})
    if boundary.get("accepts_shell_commands") is not False:
        errors.append("Executor boundary must explicitly reject shell commands")
    try:
        load_policy_config(root / "configs" / "policy.v1.yaml")
        load_verification_config(root / "configs" / "verification.v1.yaml")
    except (OSError, ValueError) as exc:
        errors.append(f"Invalid runtime configuration: {exc}")
    if errors:
        print("\n".join(errors))
        return 1
    print(f"Validated {len(CONTRACTS)} schemas and {len(examples)} synthetic examples.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
