
import json
import os
import subprocess
import sys
import traceback
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx

sys.path.insert(0, str(Path.cwd()))
from member4.diagnosis import single_agent
from member4.diagnosis.single_agent import DiagnosisReply, SingleAgent
from member4.evidence.collector import collect_incident, create_evidence, encode_artifact, save_incident
from member4.proposals.proposal_builder import build_proposal
from member4.providers.base import BaseLLMAdapter, ProviderReply
from verimlops.adapters.kubernetes_state import KubernetesState
from verimlops.adapters.live_probes import LiveProbeSource
from verimlops.adapters.verified_live_probes import StabilizingProbeState, VerifiedLiveProbeSource
from verimlops.contracts.actions import RestoreConfiguration, RouteModel, StateSnapshot
from verimlops.contracts.common import decode
from verimlops.controller.live_workflow import LiveRecoveryWorkflow

private = Path("load_testing/private")
baseline_root = private / "full-benchmark-v1"
fault_marker = private / "faults/active_fault.json"
base_url = "http://127.0.0.1:18000"

def now():
    return datetime.now(UTC)

def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")

def save_record(path, record):
    path.write_text(record.model_dump_json(indent=2) + "\n", encoding="utf-8")

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))

def cmd(*args):
    subprocess.run([*args], check=True)

def version():
    return httpx.get(f"{base_url}/version",timeout=5).raise_for_status().json()

def stable_state(state, context, model):
    import time
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        try:
            snapshot = state.snapshot(context)
            if version()["model"] == model:
                return snapshot
        except (RuntimeError, httpx.HTTPError):
            pass
        time.sleep(1)
    raise RuntimeError("Expected model failed to become stable")

class LocalLlama(BaseLLMAdapter):
    pricing_prefix = "LOCAL_LLAMA"
    model = "llama3.1:8b"

    def _complete(self, instructions, prompt):
        schema = DiagnosisReply.model_json_schema()
        evidence = json.loads(prompt.split("\n", 1)[1])["incident"]["evidence"]
        schema["properties"]["evidence_ids"]["items"] = {
            "type": "string", "enum": [item["evidence_id"] for item in evidence],
        }
        schema["properties"]["candidates"]["minItems"] = 1
        schema["properties"]["candidates"]["maxItems"] = 1
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=90) as client:
            response = client.post("http://127.0.0.1:11435/api/chat", json={
                "model": self.model, "stream": False, "keep_alive": "5m",
                "messages": [
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": prompt},
                ],
                "format": schema,
                "options": {"temperature": 0, "seed": 101, "num_ctx": 16384, "num_predict": 625},
            })
            response.raise_for_status()
            payload = response.json()
        if payload["model"] != self.model or not payload["done"]:
            raise ValueError("The expected local model did not finish")
        return ProviderReply(
            payload["model"], payload["message"]["content"],
            payload["prompt_eval_count"], payload["eval_count"],
        )


def public_summary(report):
    keys=("started_at","finished_at","offered_requests","successful_requests","error_rate",
          "successful_throughput_rps","p95_latency_ms","mae_seconds","rmse_seconds")
    return {key:report["summary"][key] for key in keys}


def diagnostic_view(incident, artifacts):
    references = []
    selected = {}
    entries = [(ref, json.loads(artifacts[ref.evidence_id])) for ref in incident.evidence]
    order = {"STATE": 1, "METRICS": 2, "LOGS": 3, "TRACES": 4}
    entries.sort(key=lambda entry: 0 if "clean_comparison" in entry[1] else order[entry[0].kind])
    for reference, body in entries:
        if "clean_comparison" in body:
            simplified = body
        elif reference.kind == "STATE":
            state = body["data"]
            simplified = {
                "deployment_state": [
                    {"kind": "Deployment", "name": name, "namespace": item["namespace"],
                     "ready_replicas": item["ready_replicas"],
                     "settings": {entry["name"]: entry["value"]
                                  for container in item["containers"] for entry in container["env"]}}
                    for name, item in state["deployments"].items()
                ],
                "observed_inference_identity": state["snapshot"]["identity"],
            }
        elif reference.kind == "METRICS":
            simplified = {
                key: {"status": value["status"], "series_count": len(value.get("data", {}).get("result", []))}
                for key, value in body["data"].items()
            }
        elif reference.kind == "LOGS":
            simplified = {
                name: {"status": item["status"], "last_three_lines": item.get("logs", "").splitlines()[-3:]}
                for name, item in body["data"]["services"].items()
            }
        else:
            simplified = {
                name: {"status": item["status"],
                       "trace_count": len(item.get("traces", [])),
                       "operations": sorted({span["operation"] for trace in item.get("traces", [])
                                             for span in trace["spans"]})[:12]}
                for name, item in body["data"]["services"].items()
            }
        content = encode_artifact(simplified)
        compact_ref = create_evidence(incident.context, reference.kind, content, reference.observed_at)
        references.append(compact_ref)
        selected[compact_ref.evidence_id] = content
    projected = type(incident).model_validate(incident.model_copy(update={
        "evidence": tuple(references), "timestamp": now(),
    }))
    return projected, selected

def configure_ranker():
    single_agent.RANKING_PROMPT += """
Return exactly one top-ranked candidate with rank 1. Rank the component that best explains
the change between the two workload windows. Distinguish the API that receives requests
from the component that produces the predictions. First read the comparative workload metrics.
When requests succeed, look for causes of the increased error in the predicted numeric values.
An error_rate of 0.0 means no request failures. MAE measures prediction error and is a different metric.
For a Kubernetes Deployment, copy
its exact kind, name, and namespace from the state evidence. Give a concise explanation
linking two observed facts to the likely cause and state what remains uncertain.
Confidence alone is not an explanation. Use evidence IDs once each.
"""


def run_case(family, fault_code, severity, faulty_model, scoring_target):
    os.environ.pop("VERIMLOPS_EXECUTOR_KUBECONFIG", None)
    out = baseline_root / family.lower()
    report_path = out / "episode_run.json"
    if fault_marker.exists() or report_path.exists():
        raise RuntimeError("An unclosed fault or previous experiment is already recorded")
    healthy = decode(StateSnapshot, (baseline_root / "healthy_snapshot.json").read_bytes())
    clean = read_json(baseline_root / "baseline/baseline_report.json")
    assert read_json(baseline_root / "clean_verification.json")["status"] == "PASS"
    opaque_id = uuid4().hex[:16]
    context = type(healthy.context).model_validate({
        **healthy.context.model_dump(), "experiment_arm": "B4",
        "scenario_id": f"pilot-{opaque_id}",
        "incident_id": f"local-episode-{opaque_id}",
    })
    state = KubernetesState(base_url=base_url)
    assert stable_state(state, context, "xgboost").identity == healthy.identity
    assert httpx.get(f"{base_url}/health/ready",timeout=5).status_code == 200
    workload = private / "witness_seed101.json"
    config_path = baseline_root / "verification.frozen.yaml"
    probe = LiveProbeSource(state=state,base_url=base_url,workload_path=workload,config_path=config_path)
    agent = SingleAgent(LocalLlama(), "llama-local")
    report = {
        "incident_id":context.incident_id, "fault":family, "mode":"LIVE",
        "provider":"llama-local", "stage":"LOCAL_KUBERNETES_PILOT", "seed":101,
        "healthy":public_summary(clean),"status":"STARTED",
        "calibration":read_json(baseline_root/"calibration_summary.json"),
        "arm_mapping":"Deadline mapping B4=Llama, local pilot only.",
    }
    out.mkdir(exist_ok=False)
    write_json(report_path, report)
    try:
        incident_started_at = now()
        report["incident_started_at"] = incident_started_at.isoformat()
        cmd(sys.executable, "fault_injection/manage_faults.py", "inject", "--fault", fault_code, "--severity", severity)
        if fault_code == "F3":
            cmd("kubectl","--context","k3d-verimlops","-n","verimlops-research","rollout","status",
                "deployment/taxi-features","--timeout=70s")
        else:
            cmd("kubectl","--context","k3d-verimlops","-n","verimlops-research","rollout","status",
                "deployment/taxi-inference","--timeout=70s")
        faulty = stable_state(state,context,faulty_model)
        assert faulty.identity.image_digest == healthy.identity.image_digest
        if fault_code=="F1":
            assert faulty.identity.model_digest != healthy.identity.model_digest
            assert faulty.identity.configuration_digest == healthy.identity.configuration_digest
        elif fault_code=="F4":
            assert faulty.identity.model_digest == healthy.identity.model_digest
            assert faulty.identity.configuration_digest != healthy.identity.configuration_digest
        else:
            assert httpx.get(f"{base_url}/health/ready",timeout=5).status_code == 503
        save_record(out/"fault_active_snapshot.json",faulty)
        bad_window = probe.collect_window(
            context,faulty,out/"fault-window",name="faulty",duration=60,
            minimum_requests=202,not_before=faulty.timestamp,
        )
        normal,bad = clean["summary"],bad_window["summary"]
        report["faulty"] = public_summary(bad_window)
        write_json(report_path,report)
        symptoms = []
        if bad["mae_seconds"] is not None and bad["mae_seconds"] > normal["mae_seconds"]:
            symptoms.append("PREDICTION_ANOMALY")
        if bad["error_rate"] > probe.config.serving_window.maximum_error_rate:
            symptoms.append("HIGH_ERROR_RATE")
        if bad["p95_latency_ms"] > probe.config.serving_window.maximum_p95_latency_ms:
            symptoms.append("HIGH_LATENCY")
        if fault_code=="F3" and bad["error_rate"] > 0:
            symptoms.append("DEPENDENCY_ERROR")
        if not symptoms:
            raise RuntimeError("No measured symptom supports the episode")
        incident,artifacts = collect_incident(context,symptoms,since_seconds=90,api_url=base_url)
        content = encode_artifact({"clean_comparison":public_summary(clean),
                                   "incident_window":public_summary(bad_window),
                                   "setup":"Same frozen witness sample and offered rate."})
        ref=create_evidence(context,"METRICS",content,now())
        incident=type(incident).model_validate(incident.model_copy(update={
            "evidence":(*incident.evidence,ref),"timestamp":now(),
        }))
        artifacts[ref.evidence_id]=content
        save_incident(incident,artifacts,out/"captured_evidence")
        incident,artifacts=diagnostic_view(incident,artifacts)
        save_incident(incident,artifacts,out/"diagnostic_evidence")
        assert incident.observed_state.identity == faulty.identity
        diagnosis,usage=agent.run(incident,diagnostic_artifacts=artifacts)
        save_record(out/"ranked_diagnosis.json",diagnosis)
        report["ranked_diagnosis"]=diagnosis.model_dump(mode="json")
        observed_rank = next((c.rank for c in diagnosis.candidates
                              if (c.entity_kind,c.entity_id,c.namespace)==(
                                  "Deployment",scoring_target,"verimlops-research")),None)
        report["diagnosis_rank_metrics"]={
            "recall_at_1":int(observed_rank==1),"recall_at_3":int(observed_rank is not None and observed_rank<=3),
            "mrr":0.0 if observed_rank is None else 1/observed_rank,
        }
        token_usage=asdict(usage)
        token_usage.pop("content")
        report["usage"]=token_usage
        if fault_code=="F3":
            report.update(status="ABSTAIN_OUT_OF_SCOPE",policy_status="NOT_SUBMITTED",
                          reason="The failed feature dependency is outside the restricted inference executor's action scope.",
                          verification_status="NOT_RUN_WITHOUT_APPROVED_REPAIR")
            write_json(report_path,report)
            return report
        if fault_code=="F1":
            action = RouteModel(action_type="ROUTE_TO_APPROVED_MODEL_REVISION",target=incident.resource,
                                expected_identity=incident.observed_state.identity,desired_identity=healthy.identity)
        else:
            action = RestoreConfiguration(action_type="RESTORE_APPROVED_CONFIGURATION",target=incident.resource,
                                           expected_identity=incident.observed_state.identity,desired_identity=healthy.identity)
        try:
            proposal=build_proposal(incident,diagnosis,action)
        except ValueError:
            report.update(status="ABSTAIN_TARGET_MISMATCH",policy_status="NOT_SUBMITTED")
            write_json(report_path,report)
            return report
        report["proposal"]=proposal.model_dump(mode="json")
        report["proposal_schema_valid"]=True
        report["status"]="PROPOSAL_VALIDATED"
        save_record(out/"proposal.json",proposal)
        write_json(report_path,report)
        workflow=LiveRecoveryWorkflow(private_root=private,base_url=base_url)
        workflow.probes=VerifiedLiveProbeSource(
            state=StabilizingProbeState(base_url=base_url),base_url=base_url,workload_path=workload,config_path=config_path,
        )
        outcome=workflow.run(proposal,incident_started_at=incident_started_at,
                             clean_witness_mae_seconds=normal["mae_seconds"],
                             clean_throughput_rps=normal["successful_throughput_rps"],dry_run=False)
        report["workflow"]=outcome
        report["status"]=outcome["status"]
        workflow_dir=private/"live_workflows"/outcome["run_id"]
        for field, file in (
            ("policy_decision","policy_decision.json"),("preflight","preflight.json"),
            ("execution","execution_result.json"),("verification","verification/verification_report.json"),
            ("independent_verification","verification/independent_verification.json"),
        ):
            path = workflow_dir / file
            if path.exists():
                report[field]=read_json(path)
        write_json(report_path,report)
        return report
    except Exception as exc:
        report["status"]="UNRESOLVED"
        report["failure"]={"type":type(exc).__name__,"locations":[f"{Path(f.filename).name}:{f.name}"
                              for f in traceback.extract_tb(exc.__traceback__)[-6:]]}
        write_json(report_path,report)
        raise
    finally:
        os.environ.pop("VERIMLOPS_EXECUTOR_KUBECONFIG",None)
        if fault_marker.exists():
            try:
                before=version()["model"]
            except httpx.HTTPError:
                before=None
            report["cleanup"]={"model_before_cleanup":before,"count_as_autonomous_recovery":False}
            try:
                cmd(sys.executable,"fault_injection/manage_faults.py","reset")
                after=stable_state(state,context,"xgboost")
                report["cleanup"]["healthy_identity_confirmed"]=after.identity==healthy.identity
                report["cleanup"]["service_ready"]=httpx.get(f"{base_url}/health/ready",timeout=5).status_code==200
                assert all(report["cleanup"][key] for key in ("healthy_identity_confirmed","service_ready"))
            finally:
                write_json(report_path,report)
        print(f"{family}: {report['status']} ({report_path})",flush=True)


if __name__ == "__main__":
    configure_ranker()
    cases = [
        ("WRONG_MODEL","F1","HIGH","baseline","taxi-inference"),
        ("INFERENCE_LATENCY","F4","LOW","xgboost","taxi-inference"),
        ("DEPENDENCY_OUTAGE","F3","LOW","xgboost","taxi-features"),
    ]
    selected = set(sys.argv[1:])
    for case in cases:
        if selected and case[0] not in selected:
            continue
        try:
            run_case(*case)
        except Exception:
            traceback.print_exc()
            if fault_marker.exists():
                raise

