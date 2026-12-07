
"""Live incident evidence collection for VeriMLOps."""

import argparse
import hashlib
import json
import os
import re

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx

from verimlops.adapters.kubernetes_state import (
    KubernetesState,
    RESOURCE,
    kubectl,
    get_deployment,
)

from verimlops.contracts.common import EpisodeContext

from verimlops.contracts.incidents import (
    EvidenceReference,
    IncidentBundle,
)


SOURCE = "member4-evidence-collector"

SERVICES = (
    "taxi-api",
    "taxi-features",
    "taxi-inference",
)

SYMPTOMS = (
    "HIGH_ERROR_RATE",
    "HIGH_LATENCY",
    "PREDICTION_ANOMALY",
    "DEPENDENCY_ERROR",
)

METRIC_QUERIES = {
    "request_rate_rps": (
        'sum by (instance) '
        '(rate(http_requests_total'
        '{job="taxi-services"}[1m]))'
    ),
    "server_error_rate_rps": (
        'sum by (instance) '
        '(rate(http_requests_total'
        '{job="taxi-services",status=~"5.."}[1m]))'
    ),
    "p95_latency_ms": (
        '1000 * histogram_quantile(0.95, '
        'sum by (instance, le) '
        '(rate(http_request_duration_highr_seconds_bucket'
        '{job="taxi-services"}[1m])))'
    ),
    "availability": (
        'up{job="taxi-services"}'
    ),
}


def utc_now():
    return datetime.now(timezone.utc)


def sanitize(text):
    """Best-effort credential redaction."""

    text = re.sub(
        r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*",
        "Bearer [REDACTED]",
        text,
    )

    text = re.sub(
        r"\bsk-[A-Za-z0-9_-]{10,}",
        "[REDACTED]",
        text,
    )

    text = re.sub(
        r"(?i)(password|api[_-]?key|token|secret|authorization)"
        r"""(["']?\s*[:=]\s*["']?)([^"'\s,}]+)""",
        r"\1\2[REDACTED]",
        text,
    )

    text = re.sub(
        r"(://[^:/\s]+:)[^@\s]+@",
        r"\1[REDACTED]@",
        text,
    )

    return text


def encode_artifact(value):
    return json.dumps(
        value,
        indent=2,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def collect_logs(since_seconds):
    results = {}

    for service in SERVICES:
        try:
            logs = kubectl(
                "logs",
                f"deployment/{service}",
                f"--since={since_seconds}s",
                "--tail=30",
                "--timestamps=true",
                timeout=30,
            )

            results[service] = {
                "status": "COLLECTED",
                "logs": sanitize(logs)[-6000:],
            }

        except Exception as exc:
            results[service] = {
                "status": "UNAVAILABLE",
                "reason": type(exc).__name__,
            }

    return {
        "lookback_seconds": since_seconds,
        "services": results,
    }


def collect_metrics(base_url, observed_at):
    results = {}

    with httpx.Client(timeout=10.0) as client:
        for name, query in METRIC_QUERIES.items():
            try:
                response = client.get(
                    f"{base_url.rstrip('/')}/api/v1/query",
                    params={
                        "query": query,
                        "time": observed_at.timestamp(),
                    },
                )

                response.raise_for_status()

                payload = response.json()

                if payload.get("status") != "success":
                    raise RuntimeError("Query failed")

                results[name] = {
                    "status": "COLLECTED",
                    "query": query,
                    "data": payload["data"],
                }

            except Exception as exc:
                results[name] = {
                    "status": "UNAVAILABLE",
                    "reason": type(exc).__name__,
                }

    return results


def collect_traces(base_url, since_seconds, observed_at):
    results = {}

    end_time = int(
        observed_at.timestamp() * 1_000_000
    )

    start_time = end_time - (
        since_seconds * 1_000_000
    )

    with httpx.Client(timeout=10.0) as client:
        for service in SERVICES:
            try:
                response = client.get(
                    f"{base_url.rstrip('/')}/api/traces",
                    params={
                        "service": service,
                        "start": start_time,
                        "end": end_time,
                        "limit": 3,
                    },
                )

                response.raise_for_status()

                payload = response.json()

                if payload.get("errors"):
                    raise RuntimeError("Trace query failed")

                traces = []

                for trace in payload.get("data", []):
                    spans = []

                    for span in trace.get("spans", [])[:20]:
                        spans.append({
                            "span_id": span.get("spanID"),
                            "operation": sanitize(
                                span.get("operationName", "")
                            ),
                            "start_time": span.get("startTime"),
                            "duration_us": span.get("duration"),
                            "process_id": span.get("processID"),
                            "references": span.get(
                                "references", []
                            ),
                            "tags": [
                                tag
                                for tag in span.get("tags", [])
                                if tag.get("key") in {
                                    "http.status_code",
                                    "http.response.status_code",
                                    "error",
                                    "span.kind",
                                }
                            ],
                        })

                    traces.append({
                        "trace_id": trace.get("traceID"),
                        "spans": spans,
                        "processes": {
                            key: {
                                "service_name": value.get(
                                    "serviceName"
                                )
                            }
                            for key, value in trace.get(
                                "processes", {}
                            ).items()
                        },
                    })

                results[service] = {
                    "status": "COLLECTED",
                    "traces": traces,
                }

            except Exception as exc:
                results[service] = {
                    "status": "UNAVAILABLE",
                    "reason": type(exc).__name__,
                }

    return {
        "lookback_seconds": since_seconds,
        "services": results,
    }


def collect_state(snapshot):
    deployments = {}

    for service in SERVICES:
        deployment = json.loads(
            kubectl(
                "get",
                "deployment",
                service,
                "-o",
                "json",
            )
        )

        metadata = deployment["metadata"]
        status = deployment.get("status", {})

        containers = []

        for container in deployment["spec"]["template"][
            "spec"
        ]["containers"]:

            containers.append({
                "name": container["name"],
                "image": container["image"],
                "resources": container.get("resources", {}),
                "env": [
                    item
                    for item in container.get("env", [])
                    if item.get("name") in {
                        "ACTIVE_MODEL",
                        "FEATURE_FAULT_MODE",
                        "INFERENCE_DELAY_MS",
                        "FEATURE_URL",
                        "INFERENCE_URL",
                    }
                    and "value" in item
                ],
            })

        deployments[service] = {
            "name": metadata["name"],
            "namespace": metadata["namespace"],
            "generation": metadata["generation"],
            "resource_version": metadata["resourceVersion"],
            "observed_generation": status.get(
                "observedGeneration", 0
            ),
            "replicas": deployment["spec"].get(
                "replicas", 1
            ),
            "ready_replicas": status.get(
                "readyReplicas", 0
            ),
            "containers": containers,
        }

    pods = json.loads(
        kubectl("get", "pods", "-o", "json")
    )

    pod_states = []

    for pod in pods["items"]:
        name = pod["metadata"]["name"]

        if not name.startswith(SERVICES):
            continue

        status = pod.get("status", {})

        pod_states.append({
            "name": name,
            "phase": status.get("phase"),
            "containers": [
                {
                    "name": item["name"],
                    "ready": item.get("ready"),
                    "restart_count": item.get(
                        "restartCount", 0
                    ),
                    "image_id": item.get("imageID"),
                }
                for item in status.get(
                    "containerStatuses", []
                )
            ],
        })

    return {
        "snapshot": snapshot.model_dump(mode="json"),
        "deployments": deployments,
        "pods": pod_states,
    }


def create_evidence(context, kind, content, observed_at):
    return EvidenceReference(
        schema_version="1.0.0",
        record_type="EvidenceReference",
        record_id=f"record-{uuid4().hex}",
        context=context,
        timestamp=utc_now(),
        source=SOURCE,
        synthetic=False,
        evidence_id=f"ev-{uuid4().hex}",
        kind=kind,
        visibility="diagnostic",
        content_digest=(
            "sha256:"
            + hashlib.sha256(content).hexdigest()
        ),
        observed_at=observed_at,
    )


def collect_incident(
    context,
    symptoms,
    *,
    api_url="http://127.0.0.1:8000",
    prometheus_url="http://127.0.0.1:9090",
    jaeger_url="http://127.0.0.1:16686",
    since_seconds=120,
):
    if context.experiment_arm == "TRACK_A":
        raise ValueError(
            "Live collection cannot use TRACK_A"
        )

    if since_seconds <= 0:
        raise ValueError("Lookback must be positive")

    if not symptoms or not set(symptoms) <= set(SYMPTOMS):
        raise ValueError("Invalid symptoms")

    print("Collecting Kubernetes snapshot...")

    state_adapter = KubernetesState(
        base_url=api_url
    )

    snapshot = state_adapter.snapshot(context)

    observed_at = snapshot.timestamp

    references = []
    artifacts = {}

    def add_artifact(kind, value):
        content = encode_artifact({
            "collection_anchor": observed_at.isoformat(),
            "collected_at": utc_now().isoformat(),
            "data": value,
        })

        reference = create_evidence(
            context,
            kind,
            content,
            utc_now(),
        )

        references.append(reference)
        artifacts[reference.evidence_id] = content

    print("Collecting application logs...")

    add_artifact(
        "LOGS",
        collect_logs(since_seconds),
    )

    print("Collecting Prometheus metrics...")

    add_artifact(
        "METRICS",
        collect_metrics(
            prometheus_url,
            observed_at,
        ),
    )

    print("Collecting Jaeger traces...")

    add_artifact(
        "TRACES",
        collect_traces(
            jaeger_url,
            since_seconds,
            observed_at,
        ),
    )

    print("Collecting deployment and pod state...")

    add_artifact(
        "STATE",
        collect_state(snapshot),
    )

    final_snapshot = state_adapter.snapshot(context)

    if (
        final_snapshot.resource_version
        != snapshot.resource_version
        or final_snapshot.identity != snapshot.identity
    ):
        raise RuntimeError(
            "Inference state changed during collection"
        )

    incident = IncidentBundle(
        schema_version="1.0.0",
        record_type="IncidentBundle",
        record_id=f"incident-{uuid4().hex}",
        context=context,
        timestamp=utc_now(),
        source=SOURCE,
        synthetic=False,
        resource=RESOURCE,
        observed_state=snapshot,
        symptoms=tuple(symptoms),
        evidence=tuple(references),
    )

    return incident, artifacts


def save_incident(incident, artifacts, output_dir):
    output = Path(output_dir)

    expected_ids = {
        ref.evidence_id
        for ref in incident.evidence
    }

    if set(artifacts) != expected_ids:
        raise ValueError("Evidence ID mismatch")

    for reference in incident.evidence:
        content = artifacts[reference.evidence_id]

        digest = (
            "sha256:"
            + hashlib.sha256(content).hexdigest()
        )

        if digest != reference.content_digest:
            raise ValueError("Evidence digest mismatch")

    output.mkdir(
        parents=True,
        exist_ok=False,
        mode=0o700,
    )

    evidence_dir = output / "evidence"
    evidence_dir.mkdir(mode=0o700)

    incident_path = output / "incident_bundle.json"

    incident_path.write_text(
        incident.model_dump_json(indent=2),
        encoding="utf-8",
    )

    incident_path.chmod(0o600)

    manifest = {}

    for reference in incident.evidence:
        evidence_id = reference.evidence_id
        content = artifacts[evidence_id]

        filename = f"{evidence_id}.json"
        path = evidence_dir / filename

        path.write_bytes(content)
        path.chmod(0o600)

        manifest[evidence_id] = {
            "kind": reference.kind,
            "file": f"evidence/{filename}",
            "content_digest": reference.content_digest,
            "bytes": len(content),
        }

    manifest_path = output / "evidence_manifest.json"

    manifest_path.write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )

    manifest_path.chmod(0o600)

    return output


def load_incident(output_dir):
    """Reload saved evidence for diagnosis agents."""

    root = Path(output_dir)

    incident = IncidentBundle.model_validate_json(
        (root / "incident_bundle.json").read_bytes()
    )

    artifacts = {}

    for reference in incident.evidence:
        path = (
            root
            / "evidence"
            / f"{reference.evidence_id}.json"
        )

        content = path.read_bytes()

        digest = (
            "sha256:"
            + hashlib.sha256(content).hexdigest()
        )

        if digest != reference.content_digest:
            raise ValueError(
                "Saved evidence failed integrity check"
            )

        artifacts[reference.evidence_id] = content

    return incident, artifacts


def main():
    parser = argparse.ArgumentParser(
        description="Collect live VeriMLOps evidence"
    )

    parser.add_argument(
        "--scenario",
        required=True,
    )

    parser.add_argument(
        "--arm",
        required=True,
        choices=[
            "B0", "B1", "B2", "B3", "B4",
            "A1", "A2", "A3",
        ],
    )

    parser.add_argument(
        "--symptom",
        action="append",
        required=True,
        choices=SYMPTOMS,
    )

    parser.add_argument("--incident-id")

    parser.add_argument(
        "--seed",
        type=int,
        default=101,
    )

    parser.add_argument(
        "--since",
        type=int,
        default=120,
    )

    parser.add_argument(
        "--api-url",
        default="http://127.0.0.1:8000",
    )

    parser.add_argument(
        "--prometheus-url",
        default="http://127.0.0.1:9090",
    )

    parser.add_argument(
        "--jaeger-url",
        default="http://127.0.0.1:16686",
    )

    parser.add_argument(
        "--output",
        required=True,
    )

    args = parser.parse_args()

    os.umask(0o077)

    context = EpisodeContext(
        incident_id=(
            args.incident_id
            or f"live-{uuid4().hex}"
        ),
        scenario_id=args.scenario,
        experiment_arm=args.arm,
        workload_seed=args.seed,
    )

    incident, artifacts = collect_incident(
        context,
        args.symptom,
        api_url=args.api_url,
        prometheus_url=args.prometheus_url,
        jaeger_url=args.jaeger_url,
        since_seconds=args.since,
    )

    output = save_incident(
        incident,
        artifacts,
        args.output,
    )

    load_incident(output)

    print()
    print("INCIDENT COLLECTION COMPLETE")
    print(f"Incident: {context.incident_id}")
    print(f"Evidence artifacts: {len(artifacts)}")
    print(f"Output: {output}")
    print("Evidence integrity: PASSED")

    for reference in incident.evidence:
        print(
            f"{reference.kind}: "
            f"{reference.evidence_id}"
        )


if __name__ == "__main__":
    main()
