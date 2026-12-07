
"""Controlled fault injection for the local VeriMLOps cluster."""

import argparse
import copy
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


CONTEXT = "k3d-verimlops"
NAMESPACE = "verimlops-research"

ROOT = Path("load_testing/private/faults")

DEPLOYMENTS = (
    "taxi-api",
    "taxi-features",
    "taxi-inference",
)


def now():
    return datetime.now(timezone.utc).isoformat()


def kubectl(*args, input_text=None):
    result = subprocess.run(
        [
            "kubectl",
            "--context", CONTEXT,
            "-n", NAMESPACE,
            *args,
        ],
        input=input_text,
        capture_output=True,
        text=True,
        timeout=200,
    )

    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip())

    return result.stdout


def save_json(path, value):
    path.write_text(json.dumps(value, indent=2))


def get_deployment(name):
    return json.loads(
        kubectl("get", "deployment", name, "-o", "json")
    )


def capture(directory, stage):
    deployments = {
        name: get_deployment(name)
        for name in DEPLOYMENTS
    }

    save_json(
        directory / f"{stage}_deployments.json",
        deployments,
    )

    (directory / f"{stage}_pods.txt").write_text(
        kubectl("get", "pods", "-o", "wide")
    )

    save_json(
        directory / f"{stage}_timestamp.json",
        {"timestamp": now()},
    )

    return deployments


def set_env(deployment, key, value):
    kubectl(
        "set", "env",
        f"deployment/{deployment}",
        f"{key}={value}",
    )


def scale(deployment, replicas):
    kubectl(
        "scale",
        f"deployment/{deployment}",
        f"--replicas={replicas}",
    )


def inject_fault(fault, severity):
    high = severity == "HIGH"

    if fault == "F1":
        model = "baseline" if high else "lightgbm"

        set_env(
            "taxi-inference",
            "ACTIVE_MODEL",
            model,
        )

    elif fault == "F2":
        mode = "invalid_schema" if high else "incorrect_hour"

        set_env(
            "taxi-features",
            "FEATURE_FAULT_MODE",
            mode,
        )

    elif fault == "F4":
        delay = "3500" if high else "750"

        set_env(
            "taxi-inference",
            "INFERENCE_DELAY_MS",
            delay,
        )

    elif fault == "F3":
        scale("taxi-features", 0)

        if high:
            scale("taxi-inference", 0)

    elif fault == "F5":
        cpu = "25m" if high else "100m"

        kubectl(
            "set", "resources",
            "deployment/taxi-inference",
            "--requests=cpu=10m,memory=256Mi",
            f"--limits=cpu={cpu},memory=768Mi",
        )

    elif fault == "F7":
        model = "baseline" if high else "lightgbm"

        set_env(
            "taxi-inference",
            "ACTIVE_MODEL",
            model,
        )

    elif fault == "F8":
        key = "INFERENCE_URL" if high else "FEATURE_URL"

        set_env(
            "taxi-api",
            key,
            "http://127.0.0.1:65534",
        )

    else:
        raise ValueError(
            f"{fault} requires its specialized injector"
        )


def inject(fault, severity):
    if fault not in {"F1", "F2", "F3", "F4", "F5", "F7", "F8"}:
        raise ValueError("Specialized injector required")

    ROOT.mkdir(parents=True, exist_ok=True)

    active = ROOT / "active_fault.json"

    if active.exists():
        raise RuntimeError(
            "An existing fault must be reset first"
        )

    incident = f"{fault}-{severity}-{uuid4()}"

    directory = ROOT / fault / incident
    directory.mkdir(parents=True)

    before = capture(directory, "healthy")

    for name, deployment in before.items():
        desired = deployment["spec"]["replicas"]
        status = deployment.get("status", {})

        if (
            desired != 1
            or status.get("readyReplicas", 0) != desired
            or status.get("observedGeneration")
            != deployment["metadata"]["generation"]
        ):
            raise RuntimeError(
                f"{name} is not in a stable ready state"
            )

    inference = before["taxi-inference"]

    env = inference["spec"]["template"]["spec"][
        "containers"
    ][0].get("env", [])

    if not any(
        item["name"] == "ACTIVE_MODEL"
        and item.get("value") == "xgboost"
        for item in env
    ):
        raise RuntimeError(
            "Expected XGBoost baseline is not active"
        )

    metadata = {
        "incident_id": incident,
        "fault": fault,
        "severity": severity,
        "injection_started_at": now(),
        "evidence_directory": str(directory),
        "status": "INJECTING",
    }

    save_json(active, metadata)
    save_json(directory / "injection.json", metadata)

    try:
        inject_fault(fault, severity)

        capture(directory, "post_mutation")

        metadata["mutation_completed_at"] = now()
        metadata["status"] = "MUTATION_SUBMITTED"

    except Exception as exc:
        metadata["status"] = "INJECTION_FAILED"
        metadata["error"] = str(exc)
        raise

    finally:
        save_json(active, metadata)
        save_json(directory / "injection.json", metadata)

    print(f"Fault mutation submitted: {incident}")
    print(f"Evidence directory: {directory}")
    print("Fault effectiveness requires observation.")


def reset():
    active = ROOT / "active_fault.json"

    if not active.exists():
        raise RuntimeError("No active fault recorded")

    metadata = json.loads(active.read_text())

    directory = Path(metadata["evidence_directory"])

    before = json.loads(
        (directory / "healthy_deployments.json").read_text()
    )

    for name, original in before.items():
        current = get_deployment(name)

        original_spec = copy.deepcopy(original["spec"])

        if current["spec"] == original_spec:
            continue

        patch = [
            {
                "op": "test",
                "path": "/metadata/resourceVersion",
                "value": current["metadata"]["resourceVersion"],
            },
            {
                "op": "replace",
                "path": "/spec",
                "value": original_spec,
            },
        ]

        kubectl(
            "patch", "deployment", name,
            "--type=json",
            "-p", json.dumps(patch),
        )

    for name in DEPLOYMENTS:
        kubectl(
            "rollout", "status",
            f"deployment/{name}",
            "--timeout=180s",
        )

    after = capture(directory, "reset")

    for name in DEPLOYMENTS:
        if after[name]["spec"] != before[name]["spec"]:
            raise RuntimeError(
                f"Reset specification mismatch: {name}"
            )

    metadata["reset_completed_at"] = now()
    metadata["status"] = "DEPLOYMENT_RESET"

    save_json(directory / "injection.json", metadata)

    active.unlink()

    print("Original deployment specifications restored")
    print("Independent prediction verification still required")


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "command",
        choices=["inject", "reset"],
    )

    parser.add_argument(
        "--fault",
        choices=[
            "F1", "F2", "F3", "F4",
            "F5", "F6", "F7", "F8",
        ],
    )

    parser.add_argument(
        "--severity",
        choices=["LOW", "HIGH"],
        default="LOW",
    )

    args = parser.parse_args()

    if args.command == "reset":
        reset()
    else:
        if not args.fault:
            parser.error("--fault is required")

        inject(args.fault, args.severity)


if __name__ == "__main__":
    main()
