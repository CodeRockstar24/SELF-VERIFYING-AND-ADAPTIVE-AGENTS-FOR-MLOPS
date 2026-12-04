"""Launch an isolated training configuration fault."""

import argparse
import copy
import subprocess
from pathlib import Path
from uuid import uuid4

import yaml


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--severity",
        choices=["LOW", "HIGH"],
        required=True,
    )

    parser.add_argument(
        "--apply",
        action="store_true",
    )

    args = parser.parse_args()

    source = Path(
        "infrastructure/kubernetes/training-worker.yaml"
    )

    documents = list(
        yaml.safe_load_all(source.read_text())
    )

    job = copy.deepcopy(next(
        doc for doc in documents
        if doc["kind"] == "Job"
    ))

    incident = f"f6-{args.severity.lower()}-{uuid4().hex[:12]}"

    job["metadata"]["name"] = incident

    container = job["spec"]["template"]["spec"][
        "containers"
    ][0]

    rounds = "1" if args.severity == "HIGH" else "10"

    container.setdefault("env", []).append({
        "name": "TRAINING_BOOST_ROUNDS",
        "value": rounds,
    })

    for mount in container["volumeMounts"]:
        if mount["name"] == "training-output":
            mount["subPath"] = (
                f"{incident}/{mount['subPath']}"
            )

    directory = (
        Path("load_testing/private/faults/F6")
        / incident
    )

    directory.mkdir(parents=True)

    manifest = directory / "training-job.yaml"

    manifest.write_text(
        yaml.safe_dump(job, sort_keys=False)
    )

    print(f"Incident: {incident}")
    print(f"Boosting rounds: {rounds}")
    print(f"Manifest: {manifest}")

    if args.apply:
        subprocess.run([
            "kubectl",
            "--context", "k3d-verimlops",
            "apply", "-f", str(manifest),
        ], check=True)

    else:
        print("Manifest generated. No training initiated.")


if __name__ == "__main__":
    main()
