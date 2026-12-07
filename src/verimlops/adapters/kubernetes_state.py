
"""Live Kubernetes state observation for Member 3."""

import copy
import hashlib
import json
import re
import subprocess
import os

from datetime import datetime, timezone
from uuid import uuid4

import httpx

from verimlops.contracts.actions import StateSnapshot
from verimlops.contracts.common import (
    EpisodeContext,
    ResourceRef,
    StateIdentity,
)


NAMESPACE = "verimlops-research"
DEPLOYMENT = "taxi-inference"
KUBE_CONTEXT = "k3d-verimlops"

RESOURCE = ResourceRef(
    namespace=NAMESPACE,
    kind="Deployment",
    name=DEPLOYMENT,
)


def utc_now():
    return datetime.now(timezone.utc)


def kubectl(*args, timeout=20, input_text=None):
    command = ["kubectl"]

    kubeconfig = os.getenv(
        "VERIMLOPS_EXECUTOR_KUBECONFIG"
    )

    if kubeconfig:
        command.extend(["--kubeconfig", kubeconfig])

    result = subprocess.run(
        [
            *command,
            "--context", KUBE_CONTEXT,
            "-n", NAMESPACE,
            *args,
        ],
        input=input_text,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
    )

    return result.stdout


def digest_json(value):
    encoded = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")

    return "sha256:" + hashlib.sha256(
        encoded
    ).hexdigest()


def configuration_digest(deployment):
    spec = copy.deepcopy(deployment["spec"])

    metadata = spec["template"]["metadata"]
    annotations = metadata.get("annotations", {})

    if "verimlops.io/restarted-at" in annotations:
        annotations.pop("verimlops.io/restarted-at")

        if not annotations:
            metadata.pop("annotations", None)

    # Model routing is represented separately
    # by the model artifact digest.
    containers = spec["template"]["spec"]["containers"]

    for container in containers:
        container["env"] = [
            item
            for item in container.get("env", [])
            if item["name"] != "ACTIVE_MODEL"
        ]

    return digest_json(spec)


def get_deployment():
    return json.loads(
        kubectl(
            "get",
            "deployment",
            DEPLOYMENT,
            "-o",
            "json",
        )
    )


def get_running_image_digest(deployment):
    selector = deployment["spec"]["selector"]

    if selector.get("matchExpressions"):
        raise RuntimeError(
            "Unsupported deployment selector"
        )

    labels = selector["matchLabels"]

    label_selector = ",".join(
        f"{key}={value}"
        for key, value in sorted(labels.items())
    )

    pods = json.loads(
        kubectl(
            "get", "pods",
            "-l", label_selector,
            "-o", "json",
        )
    )["items"]

    digests = set()
    ready_count = 0

    for pod in pods:
        if pod["metadata"].get("deletionTimestamp"):
            continue

        statuses = pod.get(
            "status", {}
        ).get("containerStatuses", [])

        if len(statuses) != 1:
            raise RuntimeError(
                "Unexpected container count"
            )

        container = statuses[0]

        if not container.get("ready"):
            raise RuntimeError(
                "Inference container is not ready"
            )

        image_id = container["imageID"]

        match = re.search(
            r"sha256:[0-9a-f]{64}$",
            image_id,
        )

        if not match:
            raise RuntimeError(
                "Missing immutable image digest"
            )

        digests.add(match.group(0))
        ready_count += 1

    if len(digests) != 1:
        raise RuntimeError(
            "Missing or inconsistent running images"
        )

    if ready_count != deployment["spec"].get(
        "replicas", 1
    ):
        raise RuntimeError(
            "Running replica count mismatch"
        )

    return digests.pop()


class KubernetesState:

    def __init__(
        self,
        base_url="http://localhost:8000",
    ):
        self.base_url = base_url.rstrip("/")

    def snapshot(
        self,
        context: EpisodeContext,
    ) -> StateSnapshot:

        deployment = get_deployment()

        metadata = deployment["metadata"]
        status = deployment.get("status", {})

        generation = metadata["generation"]

        observed_generation = status.get(
            "observedGeneration", 0
        )

        desired_replicas = deployment["spec"].get(
            "replicas", 1
        )

        ready_replicas = status.get(
            "readyReplicas", 0
        )

        if observed_generation != generation:
            raise RuntimeError(
                "Deployment rollout is incomplete"
            )

        if desired_replicas != ready_replicas:
            raise RuntimeError(
                "Deployment replicas are not ready"
            )

        image_digest = get_running_image_digest(
            deployment
        )

        response = httpx.get(
            f"{self.base_url}/version",
            timeout=5.0,
        )

        response.raise_for_status()
        version = response.json()

        # Reject observations if the deployment
        # changed while the snapshot was collected.
        latest = get_deployment()

        if (
            latest["metadata"]["resourceVersion"]
            != metadata["resourceVersion"]
        ):
            raise RuntimeError(
                "Deployment changed during observation"
            )

        identity = StateIdentity(
            image_digest=image_digest,
            model_digest=version["model_digest"],
            feature_schema_digest=version[
                "feature_schema_digest"
            ],
            configuration_digest=configuration_digest(
                deployment
            ),
        )

        return StateSnapshot(
            schema_version="1.0.0",
            record_type="StateSnapshot",
            record_id=f"state-{uuid4()}",
            context=context,
            timestamp=utc_now(),
            source="member3-kubernetes-state",
            synthetic=False,
            resource=RESOURCE,
            identity=identity,
            resource_version=metadata[
                "resourceVersion"
            ],
            generation=generation,
            observed_generation=observed_generation,
            desired_replicas=desired_replicas,
            ready_replicas=ready_replicas,
        )
