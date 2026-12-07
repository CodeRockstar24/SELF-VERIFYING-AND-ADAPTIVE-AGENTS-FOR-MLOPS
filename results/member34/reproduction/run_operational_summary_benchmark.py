"""Diagnose three local pilot cases using fixed, pseudonymous publication summaries."""

import argparse
from pathlib import Path

from dotenv import dotenv_values
from run_two_provider_study import make_case, run_study

# Evidence is written as release summaries. This runner has no telemetry input.
# The names below are fictional aliases. Ground-truth labels stay in local scoring.
CASES = (
    ("r01", "PREDICTION_ANOMALY", "component-c",
     "After a model artifact changed in component-c, errors in numeric predictions "
     "increased versus the matched baseline. The configuration was unchanged. "
     "Requests continued to return successfully."),
    ("r02", "HIGH_LATENCY", "component-c",
     "Tail latency moved from below the latency gate to above it. Requests completed. "
     "Component-c had a new settings revision and its model artifact stayed the same."),
    ("r03", "DEPENDENCY_ERROR", "component-b",
     "The request path uses component-a, then component-b, then component-c. "
     "The readiness signal for component-b showed no ready capacity. "
     "Prediction requests all failed."),
)


def release_summary(ident, symptom, observations):
    return make_case(
        ident, symptom, observations, neutral_resource=True, namespace="example-study",
        entities=("component-a", "component-b", "component-c"),
        provenance="pseudonymous categorical summary of a local experiment",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    config = dotenv_values(args.env, interpolate=False)
    if not all(config.get(key) for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY")):
        parser.error("The local environment file must contain both hosted API keys")
    return run_study(
        args.output, config, CASES, release_summary,
        evidence_kind="LOCAL_PILOT_CATEGORICAL_SUMMARY",
    )


if __name__ == "__main__":
    raise SystemExit(main())
