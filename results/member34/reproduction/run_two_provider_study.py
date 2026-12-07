"""Compare OpenAI and Claude using only fixed, fictional incident evidence."""

import argparse
import csv
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from time import perf_counter

from anthropic import Anthropic
from dotenv import dotenv_values
from member4.demo import MockProvider
from member4.diagnosis.multi_agent import compare
from member4.diagnosis.single_agent import DiagnosisReply, SingleAgent
from member4.providers.base import BaseLLMAdapter, ProviderReply
from openai import OpenAI

from verimlops.contracts import examples
from verimlops.contracts.common import ResourceRef

NAMESPACE = "verimlops-research"
ENTITIES = ("taxi-api", "taxi-features", "taxi-inference")
FIXTURES = (
    ("c01", "PREDICTION_ANOMALY", "taxi-inference",
     "Predictions succeed but matched-witness error rises. Feature row shape and "
     "values match the baseline. The prediction worker serves a different artifact."),
    ("c02", "PREDICTION_ANOMALY", "taxi-features",
     "The prediction worker's startup record gives the same model revision as "
     "yesterday. The input producer now emits duration in minutes into a seconds column."),
    ("c03", "PREDICTION_ANOMALY", "taxi-api",
     "Direct worker responses match the witness values. The public response "
     "is rounded to integer hours by a recently changed edge formatter."),
    ("c04", "HIGH_LATENCY", "taxi-inference",
     "Edge and feature response spans are stable. Worker compute spans rose from "
     "24 to 640 ms. Output distribution and HTTP success remained stable."),
    ("c05", "HIGH_LATENCY", "taxi-features",
     "Worker compute p95 stays at 24 ms. The feature span rose from 11 to 900 ms. "
     "API traces spend the extra time waiting for the feature response."),
    ("c06", "HIGH_LATENCY", "taxi-api",
     "Worker compute and feature spans stay stable. The edge response stalls "
     "after both children finish. Its serialization CPU time increased."),
    ("c07", "DEPENDENCY_ERROR", "taxi-features",
     "Both edge and worker have ready replicas. Requests fail before reaching "
     "the worker. The feature endpoint refuses connections and shows zero ready replicas."),
    ("c08", "DEPENDENCY_ERROR", "taxi-inference",
     "Feature requests succeed in traces. At the next hop the prediction worker "
     "refuses connections. Its readiness probe fails because the artifact cannot load."),
    ("c09", "HIGH_ERROR_RATE", "taxi-api",
     "Independent checks to the feature producer and worker succeed. Public "
     "requests are rejected before either child span after an edge parser change."),
)


class HostedFixtureAdapter(BaseLLMAdapter):
    pricing_prefix = "TWO_PROVIDER_STUDY"

    def __init__(self, provider, config, permitted_prompt):
        self.provider = provider
        self.permitted_prompt = permitted_prompt
        if provider == "openai":
            self.model = "gpt-4.1-mini-2025-04-14"
            self.client = OpenAI(api_key=config["OPENAI_API_KEY"],
                                 base_url="https://api.openai.com/v1", timeout=35, max_retries=0)
        else:
            self.model = "claude-haiku-4-5-20251001"
            self.client = Anthropic(api_key=config["ANTHROPIC_API_KEY"],
                                    base_url="https://api.anthropic.com", timeout=35, max_retries=0)

    def _complete(self, instructions, prompt):
        if prompt != self.permitted_prompt:
            raise ValueError("Only the exact generated study prompt may be sent")
        if self.provider == "openai":
            response = self.client.responses.parse(
                model=self.model, instructions=instructions, input=prompt,
                text_format=DiagnosisReply, max_output_tokens=850,
            )
            return ProviderReply(response.model, response.output_text,
                                 response.usage.input_tokens, response.usage.output_tokens)
        response = self.client.messages.parse(
            model=self.model, system=instructions, max_tokens=850,
            messages=[{"role": "user", "content": prompt}], output_format=DiagnosisReply,
        )
        return ProviderReply(response.model, "".join(
            block.text for block in response.content if block.type == "text"
        ), response.usage.input_tokens, response.usage.output_tokens)


def make_case(
    ident, symptom, observations, *, neutral_resource=False,
    namespace=NAMESPACE, entities=ENTITIES, provenance="hand-authored fictional benchmark fixture",
):
    base = examples.incident()
    assert base.synthetic
    resource = (
        ResourceRef(namespace=namespace, kind="Deployment", name="taxi-stack")
        if neutral_resource else base.resource
    )
    context = base.context.model_copy(update={
        "scenario_id": f"fictional-{ident}", "incident_id": f"fixture-{ident}",
    })
    body = json.dumps({
        "provenance": provenance,
        "observations": observations,
        "observed_entities": [
            {"kind": "Deployment", "name": name, "namespace": namespace} for name in entities
        ],
    }, sort_keys=True).encode()
    digest = hashlib.sha256(body).hexdigest()
    evidence = base.evidence[0].model_copy(update={
        "context": context,
        "evidence_id": f"ev-{digest[:32]}",
        "content_digest": f"sha256:{digest}",
    })
    incident = type(base).model_validate(base.model_copy(update={
        "context": context, "resource": resource, "symptoms": (symptom,), "evidence": (evidence,),
        "observed_state": base.observed_state.model_copy(update={
            "context": context, "resource": resource,
        }),
    }))
    return incident, {evidence.evidence_id: body}


def run_hosted(provider, config, incident, artifacts):
    from member4.providers.common import build_prompt

    from verimlops.contracts.incidents import agent_payload

    prompt = build_prompt({
        "incident": json.loads(agent_payload(incident)),
        "diagnostic_artifacts": {key: value.decode() for key, value in artifacts.items()},
    })
    try:
        diagnosis, response = SingleAgent(
            HostedFixtureAdapter(provider, config, prompt), provider,
        ).run(incident, diagnostic_artifacts=artifacts)
    except Exception as error:
        return None, {"error_type": type(error).__name__,
                      "http_status": getattr(error, "status_code", None)}
    usage = asdict(response)
    usage.pop("content")
    # Uncached rates used in the project pilot. USD per million tokens.
    input_rate, output_rate = (0.40, 1.60) if provider == "openai" else (1.0, 5.0)
    usage["estimated_cost_usd"] = round(
        (usage["input_tokens"] * input_rate + usage["output_tokens"] * output_rate) / 1e6, 8,
    )
    return diagnosis, usage


def aggregate(incident, artifacts, runs):
    started = perf_counter()
    agents = []
    for provider, (diagnosis, usage) in runs.items():
        reply = DiagnosisReply(candidates=diagnosis.candidates, evidence_ids=diagnosis.evidence_ids)
        agents.append(SingleAgent(MockProvider(usage["model"], reply.model_dump_json()), provider))
    diagnosis, _ = compare(incident, tuple(agents), diagnostic_artifacts=artifacts)
    latency = (perf_counter() - started) * 1000
    return diagnosis, {
        "model": "reciprocal-rank",
        "voting_latency_ms": latency,
        "latency_ms": max(usage["latency_ms"] for _, usage in runs.values()) + latency,
        "input_tokens": sum(usage["input_tokens"] for _, usage in runs.values()),
        "output_tokens": sum(usage["output_tokens"] for _, usage in runs.values()),
        "estimated_cost_usd": sum(usage["estimated_cost_usd"] for _, usage in runs.values()),
    }


def score(ident, expected, arm, incident, diagnosis, usage, *, evidence_kind):
    rank = next((candidate.rank for candidate in diagnosis.candidates
                 if (candidate.entity_kind, candidate.namespace, candidate.entity_id)
                 == ("Deployment", incident.resource.namespace, expected)),
                None) if diagnosis is not None else None
    return {
        "case": ident, "arm": arm, "expected_entity": expected,
        "incident_resource": f"{incident.resource.kind}/{incident.resource.name}",
        "evidence_kind": evidence_kind, "evidence_sha256": incident.evidence[0].content_digest,
        "response_mode": "REPLAY_OF_LIVE_COMPONENTS" if arm == "ensemble" else "LIVE",
        "schema_valid": diagnosis is not None,
        "recall_at_1": int(rank == 1), "recall_at_3": int(rank is not None and rank <= 3),
        "mrr": 1 / rank if rank is not None else 0.0,
        **usage,
    }


def run_study(
    output_path, config, fixtures, make_incident, *, evidence_kind,
    providers=("openai", "claude"), hosted_runner=run_hosted,
):
    output_path.mkdir(parents=True, exist_ok=False)
    rows = []
    with (output_path / "diagnoses.jsonl").open("w", encoding="utf-8") as log:
        with ThreadPoolExecutor(max_workers=len(providers)) as pool:
            for ident, symptom, expected, observations in fixtures:
                incident, artifacts = make_incident(ident, symptom, observations)
                tasks = {
                    provider: pool.submit(hosted_runner, provider, config, incident, artifacts)
                    for provider in providers
                }
                runs = {provider: task.result() for provider, task in tasks.items()}
                runs["ensemble"] = (aggregate(incident, artifacts, runs)
                                    if all(diagnosis is not None for diagnosis, _ in runs.values())
                                    else (None, {"error_type": "IncompleteEnsemble"}))
                for arm, (diagnosis, usage) in runs.items():
                    row = score(
                        ident, expected, arm, incident, diagnosis, usage,
                        evidence_kind=evidence_kind,
                    )
                    rows.append(row)
                    print(ident, arm, row["schema_valid"], row["recall_at_1"], flush=True)
                    log.write(json.dumps({"row": row, "diagnosis": diagnosis.model_dump(mode="json")
                                          if diagnosis is not None else None}) + "\n")
                    log.flush()
    csv_path = output_path / "diagnosis_benchmark.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, list(dict.fromkeys(key for row in rows for key in row)))
        writer.writeheader()
        writer.writerows(rows)
    return 0 if all(row["schema_valid"] for row in rows) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--neutral-resource", action="store_true",
                        help="Use a system-level incident resource for the sensitivity run")
    args = parser.parse_args()
    config = dotenv_values(args.env, interpolate=False)
    if not all(config.get(key) for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY")):
        parser.error("The local environment file must contain both hosted API keys")
    return run_study(
        args.output, config, FIXTURES,
        lambda ident, symptom, observations: make_case(
            ident, symptom, observations, neutral_resource=args.neutral_resource,
        ),
        evidence_kind="SYNTHETIC",
    )


if __name__ == "__main__":
    raise SystemExit(main())
