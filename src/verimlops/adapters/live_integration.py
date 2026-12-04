"""Live Kubernetes integration entry point for VeriMLOps."""

import json
import os
from pathlib import Path

from verimlops.adapters.kubernetes_state import KubernetesState
from verimlops.adapters.kubernetes_executor import KubernetesExecutor
from verimlops.contracts.common import StateIdentity, fingerprint
from verimlops.controller.policy import load_policy_config


def build_live_executor(
    private_root="load_testing/private",
    base_url="http://localhost:8000",
):
    root = Path(private_root).resolve()
    fault_root = root / "faults/F1"

    credentials = root / "executor-kubeconfig.json"

    if not credentials.is_file():
        raise FileNotFoundError(
            "Restricted executor credentials are required"
        )

    os.environ["VERIMLOPS_EXECUTOR_KUBECONFIG"] = str(
        credentials
    )

    policy = load_policy_config(
        fault_root / "policy.integration.yaml"
    )

    identity = StateIdentity(**json.loads(
        (fault_root / "candidate_recovery_identity.json")
        .read_text()
    ))

    approved_specs = json.loads(
        (root / "approved_specs.json").read_text()
    )

    if fingerprint(identity) not in approved_specs:
        raise ValueError("Approved specification missing")

    if fingerprint(identity) not in policy.known_good_identity_digests:
        raise ValueError("Recovery identity is not approved")

    state = KubernetesState(base_url=base_url)

    executor = KubernetesExecutor(
        state=state,
        policy_config=policy,
        approved_models={
            identity.model_digest: "xgboost",
        },
        approved_specs=approved_specs,
    )

    return state, executor, policy
