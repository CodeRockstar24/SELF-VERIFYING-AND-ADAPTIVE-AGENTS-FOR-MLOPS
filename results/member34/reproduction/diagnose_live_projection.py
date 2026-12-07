"""Send only a fixed categorical projection to hosted diagnosis providers."""

import argparse
import hashlib
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import dotenv_values
from run_four_provider_study import KEYS, PROVIDERS, SETTINGS, diagnose
from run_two_provider_study import aggregate, make_case

CATEGORIES = {
    "model_changed": ("component-c serves a different model revision.",
                      "component-c serves the baseline model revision."),
    "settings_changed": ("component-c settings differ from the baseline.",
                         "component-c settings match the baseline."),
    "prediction_error_high": ("Prediction error crossed the degradation threshold.",
                              "No elevated numeric prediction error was measured."),
    "latency_high": ("Tail latency exceeded the latency threshold.",
                     "Tail latency was within the threshold."),
    "request_failures_high": ("The request failure rate exceeded the threshold.",
                              "The request failure rate was within the threshold."),
    "features_ready": ("component-b has ready capacity.", "component-b has no ready capacity."),
    "inference_ready": ("component-c has ready capacity.", "component-c has no ready capacity."),
}
PUBLIC_ENTITIES = ("component-a", "component-b", "component-c")


def build_hosted_input(projection):
    if projection.keys() != CATEGORIES.keys() or any(
        type(flag) is not bool for flag in projection.values()
    ):
        raise ValueError("The hosted projection must contain exactly seven booleans")
    description = " ".join((
        "The request path is component-a, then component-b, then component-c.",
        *(texts[0 if projection[key] else 1] for key, texts in CATEGORIES.items()),
    ))
    case = hashlib.sha256(description.encode()).hexdigest()[:16]
    symptom = next(label for key, label in (
        ("request_failures_high", "HIGH_ERROR_RATE"), ("latency_high", "HIGH_LATENCY"),
        ("prediction_error_high", "PREDICTION_ANOMALY"),
    ) if projection[key])
    return make_case(
        case, symptom, description, neutral_resource=True, namespace="example-study",
        entities=PUBLIC_ENTITIES,
        provenance="categorical projection measured in the current local experiment",
    )


def addressable_top(result):
    if result is None:
        return False
    candidate = result.candidates[0]
    return (
        candidate.entity_kind == "Deployment" and candidate.namespace == "example-study"
        and candidate.entity_id in PUBLIC_ENTITIES
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", type=Path, required=True)
    parser.add_argument("--arm", choices=(*PROVIDERS, "ensemble"), required=True)
    args = parser.parse_args()
    incident, artifacts = build_hosted_input(json.load(sys.stdin))
    config = dotenv_values(args.env, interpolate=False)
    if any(not config.get(key) for key in KEYS):
        parser.error("All four provider keys are required")
    if any(config.get(key, value) != value for key, value in SETTINGS.items()):
        parser.error("The hosted endpoints or models differ from the frozen study settings")
    os.environ.update(SETTINGS)
    os.environ.update({key: config[key] for key in KEYS})
    os.environ.update({
        "GEMINI_INPUT_PER_M": "0.30", "GEMINI_OUTPUT_PER_M": "2.50",
        "LLAMA_INPUT_PER_M": "0.10", "LLAMA_OUTPUT_PER_M": "0.32",
    })
    providers = PROVIDERS if args.arm == "ensemble" else (args.arm,)
    with ThreadPoolExecutor(max_workers=len(providers)) as pool:
        work = {provider: pool.submit(diagnose, provider, config, incident, artifacts)
                for provider in providers}
        runs = {provider: task.result() for provider, task in work.items()}
    if args.arm == "ensemble":
        result, usage = (aggregate(incident, artifacts, runs)
                         if all(result is not None for result, _ in runs.values())
                         else (None, {"error_type": "IncompleteEnsemble"}))
    else:
        result, usage = runs[args.arm]
    addressable = addressable_top(result)
    raw_result = result.model_dump(mode="json") if result is not None else None
    print(json.dumps({
        "diagnosis": raw_result if addressable else None,
        "source_diagnosis": raw_result if not addressable else None,
        "evidence_sha256": incident.evidence[0].content_digest, "usage": usage,
        "member_usage": {provider: run[1] for provider, run in runs.items()},
    }))


if __name__ == "__main__":
    main()
