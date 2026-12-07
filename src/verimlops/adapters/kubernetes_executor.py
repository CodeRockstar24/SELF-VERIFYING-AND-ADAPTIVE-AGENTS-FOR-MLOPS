
"""Restricted Kubernetes model-routing executor."""

import json
import copy
import subprocess

from threading import Lock
from time import monotonic, sleep
from uuid import uuid4

import httpx

from verimlops.adapters.kubernetes_state import (
    KubernetesState,
    RESOURCE,
    get_deployment,
    configuration_digest,
    kubectl,
    utc_now,
)

from verimlops.contracts.actions import (
    ActionExecutionRecord,
    ExecutionRequest,
    PreflightReport,
    RouteModel,
    RestoreConfiguration,
    RollbackDeployment,
    RestartWorkload,
    desired_identity,
)

from verimlops.contracts.common import fingerprint


class KubernetesExecutor:

    def __init__(
        self, state, policy_config,
        approved_models, approved_specs=None,
    ):
        self.state = state
        self.policy = policy_config
        self.approved_models = dict(approved_models)
        self.approved_specs = copy.deepcopy(
            approved_specs or {}
        )
        self.results = {}
        self.lock = Lock()

    def _validate(self, request):
        ExecutionRequest.model_validate(request)

        action = request.proposal.action
        desired = desired_identity(action)

        if request.synthetic:
            return "REJECTED", "SYNTHETIC_REQUEST"

        if utc_now() >= request.authorization.expires_at:
            return "REJECTED", "AUTHORIZATION_EXPIRED"

        if request.authorization.policy_version != (
            self.policy.policy_version
        ):
            return "REJECTED", "POLICY_VERSION_MISMATCH"

        if action.target != RESOURCE:
            return "REJECTED", "RESOURCE_NOT_ALLOWED"

        if not isinstance(action, (
            RouteModel,
            RestoreConfiguration,
            RollbackDeployment,
            RestartWorkload,
        )):
            return "REJECTED", "UNSUPPORTED_ACTION"

        if isinstance(action, RestartWorkload):
            if not self.policy.allow_restart:
                return "REJECTED", "RESTART_NOT_ALLOWED"

        if fingerprint(desired) not in (
            self.policy.known_good_identity_digests
        ):
            return "REJECTED", "IDENTITY_NOT_APPROVED"

        if isinstance(action, (
            RestoreConfiguration,
            RollbackDeployment,
        )):
            if fingerprint(desired) not in self.approved_specs:
                return "REJECTED", "APPROVED_SPEC_NOT_FOUND"

            if desired.image_digest != action.expected_identity.image_digest:
                return "REJECTED", "CROSS_IMAGE_ROLLBACK_UNSUPPORTED"

        if action.target.namespace not in (
            self.policy.allowed_namespaces
        ):
            return "REJECTED", "NAMESPACE_NOT_ALLOWED"

        if "Deployment/taxi-inference" not in (
            self.policy.allowed_resources
        ):
            return "REJECTED", "RESOURCE_NOT_ALLOWED"

        if request.proposal.attempt > (
            self.policy.maximum_attempts
        ):
            return "REJECTED", "RETRY_BUDGET_EXCEEDED"

        if desired.image_digest not in (
            self.policy.approved_image_digests
        ):
            return "REJECTED", "IMAGE_NOT_APPROVED"

        if desired.model_digest not in (
            self.policy.approved_model_digests
        ):
            return "REJECTED", "MODEL_NOT_APPROVED"

        if desired.feature_schema_digest not in (
            self.policy.approved_feature_schema_digests
        ):
            return "REJECTED", "FEATURE_SCHEMA_NOT_APPROVED"

        if desired.configuration_digest not in (
            self.policy.approved_configuration_digests
        ):
            return "REJECTED", "CONFIGURATION_NOT_APPROVED"

        model = self.approved_models.get(
            desired.model_digest
        )

        if model not in {"xgboost", "lightgbm"}:
            return "REJECTED", "MODEL_MAPPING_NOT_APPROVED"

        current = self.state.snapshot(request.context)

        if (
            current.identity != request.checkpoint.identity
            or current.resource_version
            != request.checkpoint.resource_version
            or current.generation
            != request.checkpoint.generation
        ):
            return "CONFLICT", "STATE_CONFLICT"

        return "READY", "PREFLIGHT_READY"

    def _patch(self, request, dry_run):
        deployment = get_deployment()

        expected_version = (
            request.checkpoint.resource_version
        )

        if deployment["metadata"]["resourceVersion"] != (
            expected_version
        ):
            raise ValueError("Resource version changed")

        action = request.proposal.action
        desired = desired_identity(action)

        patch = [{
            "op": "test",
            "path": "/metadata/resourceVersion",
            "value": expected_version,
        }]

        if isinstance(action, RouteModel):
            containers = deployment["spec"]["template"][
                "spec"
            ]["containers"]

            if len(containers) != 1:
                raise ValueError("Unexpected container count")

            env = containers[0].get("env", [])

            indexes = [
                i for i, item in enumerate(env)
                if item["name"] == "ACTIVE_MODEL"
            ]

            if len(indexes) != 1:
                raise ValueError("Invalid model selector")

            index = indexes[0]
            prefix = (
                "/spec/template/spec/containers/0"
                f"/env/{index}"
            )

            patch.extend([
                {
                    "op": "test",
                    "path": prefix + "/name",
                    "value": "ACTIVE_MODEL",
                },
                {
                    "op": "replace",
                    "path": prefix + "/value",
                    "value": self.approved_models[
                        desired.model_digest
                    ],
                },
            ])

        elif isinstance(action, (
            RestoreConfiguration,
            RollbackDeployment,
        )):
            spec = copy.deepcopy(
                self.approved_specs[fingerprint(desired)]
            )

            if configuration_digest({"spec": spec}) != (
                desired.configuration_digest
            ):
                raise ValueError("Approved configuration mismatch")

            containers = spec["template"]["spec"]["containers"]
            current = deployment["spec"]["template"]["spec"]["containers"]

            if len(containers) != 1 or len(current) != 1:
                raise ValueError("Unexpected container count")

            if containers[0]["image"] != current[0]["image"]:
                raise ValueError("Image replacement unsupported")

            models = [
                item.get("value")
                for item in containers[0].get("env", [])
                if item["name"] == "ACTIVE_MODEL"
            ]

            if models != [
                self.approved_models[desired.model_digest]
            ]:
                raise ValueError("Approved model mismatch")

            patch.append({
                "op": "replace",
                "path": "/spec",
                "value": spec,
            })

        elif isinstance(action, RestartWorkload):
            annotations = copy.deepcopy(
                deployment["spec"]["template"]["metadata"]
                .get("annotations", {})
            )

            annotations["verimlops.io/restarted-at"] = (
                utc_now().isoformat()
            )

            patch.append({
                "op": "add",
                "path": "/spec/template/metadata/annotations",
                "value": annotations,
            })

        else:
            raise ValueError("Unsupported action")

        args = [
            "patch",
            "deployment",
            RESOURCE.name,
            "--type=json",
            "-p",
            json.dumps(patch),
            "-o",
            "json",
        ]

        if dry_run:
            args.append("--dry-run=server")

        if utc_now() >= request.authorization.expires_at:
            raise ValueError("Authorization expired")

        return kubectl(*args, timeout=15)

    def preflight(self, request):
        try:
            status, reason = self._validate(request)

            if status == "READY":
                self._patch(request, dry_run=True)

        except Exception:
            status = "REJECTED"
            reason = "PREFLIGHT_FAILED"

        return PreflightReport(
            schema_version="1.0.0",
            record_type="PreflightReport",
            record_id=f"preflight-{uuid4()}",
            context=request.context,
            timestamp=utc_now(),
            source="member3-kubernetes-executor",
            synthetic=request.synthetic,
            action_id=request.proposal.action_id,
            status=status,
            reason_codes=(reason,),
        )

    def execute(self, request):
        with self.lock:
            return self._execute_locked(request)

    def _observe_applied_identity(self, context, target_identity):
        """Wait briefly for the deployment and API view to converge after rollout."""
        transient_state_errors = {
            "Deployment rollout is incomplete",
            "Deployment replicas are not ready",
            "Inference container is not ready",
            "Unexpected container count",
            "Missing or inconsistent running images",
            "Running replica count mismatch",
            "Deployment changed during observation",
        }
        deadline = monotonic() + 25
        while True:
            try:
                observed = self.state.snapshot(context)
            except RuntimeError as error:
                if str(error) not in transient_state_errors or monotonic() >= deadline:
                    raise
            except httpx.HTTPStatusError as error:
                if error.response.status_code not in {502, 503, 504} or monotonic() >= deadline:
                    raise
            except httpx.RequestError:
                if monotonic() >= deadline:
                    raise
            else:
                if observed.identity == target_identity or monotonic() >= deadline:
                    return observed
            sleep(1)

    def _execute_locked(self, request):
        key = request.proposal.idempotency_key
        request_digest = fingerprint(request)
        started = utc_now()

        if key in self.results:
            previous = self.results[key]

            if previous.request_digest != request_digest:
                return self._result(
                    request, started,
                    "CONFLICT", "NOT_APPLIED",
                    None, "IDEMPOTENCY_CONFLICT",
                )

            return previous

        preflight = self.preflight(request)

        if preflight.status != "READY":
            return self._result(
                request, started,
                "CONFLICT" if preflight.status == "CONFLICT"
                else "FAILED",
                "NOT_APPLIED", None,
                preflight.reason_codes[0],
            )

        if request.dry_run:
            result = self._result(
                request, started,
                "DRY_RUN", "NOT_APPLIED",
                None, "DRY_RUN_OK",
            )

            self.results[key] = result
            return result

        mutation = "UNKNOWN"

        try:
            self._patch(request, dry_run=False)
            mutation = "APPLIED"

            kubectl(
                "rollout",
                "status",
                f"deployment/{RESOURCE.name}",
                "--timeout=180s",
                timeout=190,
            )

            after = self._observe_applied_identity(
                request.context, desired_identity(request.proposal.action)
            )

            if after.identity != (
                desired_identity(request.proposal.action)
            ):
                result = self._result(
                    request, started,
                    "FAILED", mutation,
                    after, "POST_ACTION_IDENTITY_MISMATCH",
                )
            else:
                result = self._result(
                    request, started,
                    "APPLIED", mutation,
                    after, "APPROVED_ACTION_APPLIED",
                )

        except subprocess.TimeoutExpired:
            result = self._result(
                request, started,
                "TIMED_OUT", mutation,
                None, "KUBERNETES_TIMEOUT",
            )

        except Exception as error:
            print(f"Post-patch executor error: {type(error).__name__}", flush=True)
            result = self._result(
                request, started,
                "FAILED", mutation,
                None, "KUBERNETES_EXECUTION_FAILED",
            )

        self.results[key] = result
        return result

    @staticmethod
    def _result(
        request, started, status,
        mutation, after, reason,
    ):
        finished = utc_now()

        return ActionExecutionRecord(
            schema_version="1.0.0",
            record_type="ActionExecutionRecord",
            record_id=f"execution-{uuid4()}",
            context=request.context,
            timestamp=finished,
            source="member3-kubernetes-executor",
            synthetic=request.synthetic,
            action_id=request.proposal.action_id,
            proposal_id=request.proposal.record_id,
            idempotency_key=request.proposal.idempotency_key,
            request_digest=fingerprint(request),
            started_at=started,
            finished_at=finished,
            status=status,
            mutation_state=mutation,
            before_snapshot_id=request.checkpoint.record_id,
            after_snapshot=after,
            reason_codes=(reason,),
        )
