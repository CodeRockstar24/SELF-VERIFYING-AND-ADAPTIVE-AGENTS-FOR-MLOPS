"""Compare four live hosted models and deterministic voting on matched evidence."""

import argparse
import os
from dataclasses import asdict
from pathlib import Path

from dotenv import dotenv_values
from member4.diagnosis.single_agent import DiagnosisReply, SingleAgent
from member4.providers.gemini_adapter import GeminiAdapter
from member4.providers.llama_adapter import LlamaAdapter
from run_operational_summary_benchmark import CASES, release_summary
from run_two_provider_study import FIXTURES, make_case, run_hosted, run_study

PROVIDERS = ("openai", "claude", "gemini", "llama")
NEW_PROVIDERS = {"gemini": GeminiAdapter, "llama": LlamaAdapter}
SETTINGS = {
    "GEMINI_MODEL": "gemini-3.5-flash-lite",
    "LLAMA_BASE_URL": "https://openrouter.ai/api/v1",
    "LLAMA_MODEL": "meta-llama/llama-3.3-70b-instruct",
}
KEYS = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "LLAMA_API_KEY")


def diagnose(provider, config, incident, artifacts):
    if provider not in NEW_PROVIDERS:
        return run_hosted(provider, config, incident, artifacts)
    try:
        diagnosis, response = SingleAgent(
            NEW_PROVIDERS[provider](response_schema=DiagnosisReply.model_json_schema()), provider,
        ).run(incident, diagnostic_artifacts=artifacts)
    except Exception as error:
        return None, {"error_type": type(error).__name__,
                      "http_status": getattr(error, "status_code", None)
                      or getattr(error, "code", None)}
    usage = asdict(response)
    usage.pop("content")
    usage["estimated_cost_usd"] = round(usage["estimated_cost_usd"], 8)
    return diagnosis, usage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--operational-summaries", action="store_true")
    args = parser.parse_args()
    config = dotenv_values(args.env, interpolate=False)
    if not all(config.get(key) for key in KEYS):
        parser.error("The local environment file must contain all four keys")
    for name, expected in SETTINGS.items():
        if config.get(name, expected) != expected:
            parser.error(f"This study requires {name}={expected}")
    os.environ.update(SETTINGS)
    os.environ.update({key: config[key] for key in KEYS})
    # USD per million tokens. The Llama estimate uses the router's listed rate.
    os.environ.update({
        "GEMINI_INPUT_PER_M": "0.30", "GEMINI_OUTPUT_PER_M": "2.50",
        "LLAMA_INPUT_PER_M": "0.10", "LLAMA_OUTPUT_PER_M": "0.32",
    })
    fixtures, make_incident, evidence_kind = (
        (CASES, release_summary, "LOCAL_PILOT_CATEGORICAL_SUMMARY")
        if args.operational_summaries else (FIXTURES, make_case, "SYNTHETIC")
    )
    return run_study(
        args.output, config, fixtures, make_incident,
        evidence_kind=evidence_kind, providers=PROVIDERS, hosted_runner=diagnose,
    )


if __name__ == "__main__":
    raise SystemExit(main())
