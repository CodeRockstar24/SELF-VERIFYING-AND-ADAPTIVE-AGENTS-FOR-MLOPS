
"""Matched-input LLM benchmark over three fictional case files. Sends no cluster data."""
import csv
import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

import httpx
from anthropic import Anthropic
from dotenv import dotenv_values
from openai import OpenAI

sys.path.insert(0, str(Path.cwd()))
from member4.demo import MockProvider
from member4.diagnosis import single_agent
from member4.diagnosis.multi_agent import compare
from member4.diagnosis.single_agent import DiagnosisReply, SingleAgent
from member4.proposals.proposal_builder import build_proposal
from member4.providers.base import BaseLLMAdapter, ProviderReply
from verimlops.contracts import examples
from verimlops.contracts.actions import RestoreConfiguration, RouteModel
from verimlops.contracts.common import fingerprint
from verimlops.controller.policy import PolicyConfig, PolicyController

workspace = Path(__import__("os").environ["VERIMLOPS_RESULTS_WORKSPACE"]).resolve()
output = workspace / "results/member34"
local_env = dotenv_values(workspace / "member4/.env", interpolate=False)
namespace = "verimlops-research"
rates = {"gpt-4.1-mini": (0.4,1.6), "claude-haiku-4-5": (1.0,5.0)}
provider_arms = {"openai":"B1", "gemini":"B2", "claude":"B3", "llama":"B4"}
scenarios = [
    ("WRONG_MODEL", "case-01", "taxi-inference", "PREDICTION_ANOMALY",
     "Inference deployment switched from revision r1 to r2. At matched load, prediction MAE increased "
     "from 25 to 110 seconds. All 200 HTTP requests succeeded; p95 changed from 31 to 33 ms."),
    ("INFERENCE_LATENCY", "case-02", "taxi-inference", "HIGH_LATENCY",
     "Feature processing stayed below 10 ms. Inference span p95 rose from 23 to 810 ms. One settings "
     "change in the inference deployment added 750 ms of bounded processing time. Prediction MAE stayed flat."),
    ("DEPENDENCY_OUTAGE", "case-03", "taxi-features", "DEPENDENCY_ERROR",
     "The API stayed reachable but 200 of 200 prediction calls returned 502. Traces show connection "
     "refused when the API called the feature-service endpoint, which has zero ready feature replicas. "
     "The inference service still has one ready replica."),
]
single_agent.RANKING_PROMPT += """
These are wholly fictional benchmark case files. Return at most three unique entities.
Distinguish prediction error from HTTP failures. Prefer the responsible Kubernetes Deployment
over the HTTP endpoint where the symptom surfaced. Copy names and namespaces exactly from evidence.
Cite only supplied evidence IDs. Put alternative causes for an entity in its explanation.
"""

class BenchmarkProvider(BaseLLMAdapter):
    pricing_prefix = "BENCHMARK"
    def __init__(self, name):
        self.name = name
        if name == "openai":
            self.client = OpenAI(api_key=local_env["OPENAI_API_KEY"], base_url="https://api.openai.com/v1",
                                 timeout=35, max_retries=0, default_headers={"Accept-Encoding":"gzip"})
            self.model = local_env.get("OPENAI_MODEL") or "gpt-4.1-mini"
        elif name == "claude":
            self.client = Anthropic(api_key=local_env["ANTHROPIC_API_KEY"], base_url="https://api.anthropic.com",
                                    timeout=35, max_retries=0, default_headers={"Accept-Encoding":"gzip"})
            self.model = local_env.get("ANTHROPIC_MODEL") or "claude-haiku-4-5-20251001"
        else:
            self.model = "llama3.1:8b"
    def _complete(self, instructions, prompt):
        wire = json.loads(prompt.split("\n",1)[1])
        if wire["incident"]["synthetic"] is not True or "fictional" not in instructions:
            raise ValueError("This benchmark adapter accepts fictional evidence only")
        if self.name == "openai":
            reply = self.client.responses.parse(
                model=self.model, instructions=instructions, input=prompt,
                text_format=DiagnosisReply, max_output_tokens=850,
            )
            return ProviderReply(reply.model,reply.output_text,reply.usage.input_tokens,reply.usage.output_tokens)
        if self.name == "claude":
            reply = self.client.messages.parse(
                model=self.model, max_tokens=850, system=instructions,
                messages=[{"role":"user","content":prompt}],output_format=DiagnosisReply)
            return ProviderReply(reply.model,"".join(block.text for block in reply.content if block.type == "text"),
                                 reply.usage.input_tokens,reply.usage.output_tokens)
        schema = DiagnosisReply.model_json_schema()
        schema["properties"]["evidence_ids"]["items"] = {
            "type":"string","enum":[item["evidence_id"] for item in wire["incident"]["evidence"]]}
        schema["properties"]["candidates"]["maxItems"] = 3
        with httpx.Client(trust_env=False,follow_redirects=False,timeout=60) as client:
            reply = client.post("http://127.0.0.1:11435/api/chat",json={
                "model":self.model,"stream":False,"format":schema,
                "messages":[{"role":"system","content":instructions},{"role":"user","content":prompt}],
                "options":{"temperature":0,"seed":101,"num_ctx":8192,"num_predict":700},
            }).raise_for_status().json()
        return ProviderReply(reply["model"],reply["message"]["content"],reply["prompt_eval_count"],reply["eval_count"])

def case_data(case, arm):
    fault, ident, target, symptom, description = case
    base = examples.incident()
    context = base.context.model_copy(update={"scenario_id":ident,"incident_id":f"fictional-{ident}","experiment_arm":arm})
    entities = [{"kind":"Deployment","name":name,"namespace":namespace}
                for name in ("taxi-api","taxi-features","taxi-inference")]
    body = json.dumps({"evidence_provenance":"fictional benchmark fixture",
                       "observations":description,"observed_entities":entities}, sort_keys=True).encode()
    digest = hashlib.sha256(body).hexdigest()
    evidence = examples.evidence().model_copy(update={"context":context,"evidence_id":f"ev-{digest[:32]}","content_digest":f"sha256:{digest}"})
    state = base.observed_state.model_copy(update={"context":context})
    incident = type(base).model_validate(base.model_copy(update={
        "context":context,"observed_state":state,"symptoms":(symptom,),"evidence":(evidence,),
    }))
    return incident, {evidence.evidence_id:body}

def reply_text(diagnosis):
    return json.dumps({"candidates":[candidate.model_dump(mode="json") for candidate in diagnosis.candidates],
                       "evidence_ids":list(diagnosis.evidence_ids)})

def mock_gemini(case, artifacts):
    target = "taxi-api" if case[0] == "DEPENDENCY_OUTAGE" else "taxi-inference"
    return MockProvider("gemini-synthetic-fixture",json.dumps({
        "candidates":[{"rank":1,"entity_kind":"Deployment","entity_id":target,"namespace":namespace,
                       "confidence":0.6,"explanation":"Hand-authored fixture for testing the shared benchmark interface."}],
        "evidence_ids":list(artifacts),
    }))

def controller_result(case, incident, diagnosis):
    if case[0] == "DEPENDENCY_OUTAGE":
        return {"proposed_action":None,"proposal_schema_valid":None,"controller_decision":"NOT_SUBMITTED_OUT_OF_SCOPE"}
    state = incident.observed_state.identity
    if case[0] == "WRONG_MODEL":
        action = RouteModel(action_type="ROUTE_TO_APPROVED_MODEL_REVISION",target=incident.resource,
                            expected_identity=state,desired_identity=examples.proposal().action.desired_identity)
    else:
        wanted = type(state).model_validate(state.model_copy(update={"configuration_digest":"sha256:"+"8"*64}))
        action = RestoreConfiguration(action_type="RESTORE_APPROVED_CONFIGURATION",target=incident.resource,
                                      expected_identity=state,desired_identity=wanted)
    try:
        proposal = build_proposal(incident,diagnosis,action)
    except ValueError:
        return {"proposed_action":None,"proposal_schema_valid":None,"controller_decision":"ABSTAIN_TARGET_MISMATCH"}
    desired = action.desired_identity
    policy = PolicyController(PolicyConfig(
        policy_version="synthetic-benchmark-v1",allowed_namespaces=[namespace],
        allowed_resources=["Deployment/taxi-inference"],approved_image_digests=[desired.image_digest],
        approved_model_digests=[desired.model_digest],approved_feature_schema_digests=[desired.feature_schema_digest],
        approved_configuration_digests=[desired.configuration_digest],known_good_identity_digests=[fingerprint(desired)],
        allow_restart=False,maximum_attempts=1,incident_deadline_seconds=60,authorization_ttl_seconds=30,
    ))
    result = policy.evaluate(proposal,incident.observed_state,evaluated_at=datetime.now(UTC),
                             incident_started_at=proposal.timestamp)
    return {"proposed_action":action.action_type,"proposal_schema_valid":True,"controller_decision":result.status}

def outcome_row(case, arm, provider, mode, incident, diagnosis, usage):
    rank = next((c.rank for c in diagnosis.candidates
                 if (c.entity_kind,c.entity_id,c.namespace)==("Deployment",case[2],namespace)),None)
    return {
        "fault":case[0],"case":case[1],"arm":arm,"provider":provider,"response_mode":mode,
        "evidence_kind":"SYNTHETIC","evidence_sha256":incident.evidence[0].content_digest,
        "model":usage["model"],"status":"PASS","recall_at_1":int(rank==1),"recall_at_3":int(rank is not None and rank<=3),
        "mrr":0.0 if rank is None else 1/rank,"latency_ms":usage["latency_ms"],
        "input_tokens":usage["input_tokens"],"output_tokens":usage["output_tokens"],
        "estimated_cost_usd":usage["estimated_cost_usd"],
        **controller_result(case,incident,diagnosis),
        "verification_result":"NOT_RUN_SYNTHETIC","recovery_time_seconds":None,
    }

def case_run(case, name):
    arm = provider_arms[name]
    incident, artifacts = case_data(case, arm)
    mode = "SYNTHETIC" if name=="gemini" else "LIVE"
    try:
        provider = mock_gemini(case,artifacts) if name=="gemini" else BenchmarkProvider(name)
        diagnosis, usage = SingleAgent(provider,name).run(incident,diagnostic_artifacts=artifacts)
        data = asdict(usage)
        data.pop("content")
        price = next((price for prefix,price in rates.items() if usage.model.startswith(prefix)),None)
        if price:
            data["estimated_cost_usd"] = round((usage.input_tokens*price[0]+usage.output_tokens*price[1])/1e6,8)
        elif name in {"llama","gemini"}:
            data["estimated_cost_usd"]=0.0
        return outcome_row(case,arm,name,mode,incident,diagnosis,data), diagnosis
    except Exception as exc:
        return {"fault":case[0],"case":case[1],"arm":arm,"provider":name,"response_mode":mode,
                "evidence_kind":"SYNTHETIC","evidence_sha256":incident.evidence[0].content_digest,
                "status":"FAILED","error_type":type(exc).__name__,"http_status":getattr(exc,"status_code",None),
                "verification_result":"NOT_RUN_SYNTHETIC"}, None

rows, records = [], []
with ThreadPoolExecutor(max_workers=3) as pool:
    for case in scenarios:
        runs = list(pool.map(lambda name:case_run(case,name),provider_arms))
        rows += [row for row,_ in runs]
        records += [{"row":row,"diagnosis":d.model_dump(mode="json") if d else None} for row,d in runs]
        if any(d is None for _,d in runs):
            rows.append({"fault":case[0],"case":case[1],"arm":"A3","provider":"ensemble",
                         "response_mode":"RECORDED+SYNTHETIC","evidence_kind":"SYNTHETIC",
                         "status":"INCOMPLETE_MEMBERS","verification_result":"NOT_RUN_SYNTHETIC"})
            records.append({"row":rows[-1],"diagnosis":None})
            continue
        incident, artifacts = case_data(case,"A3")
        start = perf_counter()
        agents = tuple(SingleAgent(MockProvider(row["model"],reply_text(d)),row["provider"]) for row,d in runs)
        diagnosed,_ = compare(incident,agents,diagnostic_artifacts=artifacts)
        usage = {"model":"reciprocal-rank","input_tokens":sum(row["input_tokens"] for row,_ in runs),
                 "output_tokens":sum(row["output_tokens"] for row,_ in runs),
                 "estimated_cost_usd":round(sum(row["estimated_cost_usd"] or 0 for row,_ in runs),8),
                 "latency_ms":round((perf_counter()-start)*1000,2)}
        rows.append(outcome_row(case,"A3","ensemble","RECORDED+SYNTHETIC",incident,diagnosed,usage))
        records.append({"row":rows[-1],"diagnosis":diagnosed.model_dump(mode="json"),
                        "note":"Latency is voting only. Token and cost columns sum original member runs, with no duplicate cloud charges."})
        print(case[0],[(row["provider"],row["status"],row.get("recall_at_1")) for row in rows[-5:]],flush=True)
output.mkdir(parents=True,exist_ok=True)
keys=list(dict.fromkeys(key for row in rows for key in row))
with (output/"llm_benchmark.csv").open("w",newline="",encoding="utf-8") as logfile:
    writer=csv.DictWriter(logfile,keys)
    writer.writeheader()
    writer.writerows(rows)
(output/"llm_benchmark_records.jsonl").write_text("".join(json.dumps(record)+"\n" for record in records),encoding="utf-8")
assert len(rows)==15
print("Wrote 15 benchmark rows.")

