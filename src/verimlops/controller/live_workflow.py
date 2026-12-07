
"""Live recovery workflow with policy-controlled execution."""

import json
import math

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from verimlops.adapters.live_integration import (
    build_live_executor,
)

from verimlops.adapters.live_probes import (
    LiveProbeSource,
)

from verimlops.contracts.actions import (
    ActionProposal,
    ExecutionRequest,
    desired_identity,
)

from verimlops.contracts.common import fingerprint

from verimlops.controller.policy import PolicyController

from verimlops.controller.journal import SQLiteJournal


def utc_now():
    return datetime.now(timezone.utc)


def save_json(path, value):
    Path(path).write_text(
        json.dumps(
            value,
            indent=2,
            allow_nan=False,
        ),
        encoding="utf-8",
    )


def save_record(path, record):
    Path(path).write_text(
        record.model_dump_json(indent=2),
        encoding="utf-8",
    )


class LiveRecoveryWorkflow:

    def __init__(
        self,
        private_root="load_testing/private",
        base_url="http://127.0.0.1:8000",
    ):
        self.root = Path(private_root)

        (
            self.state,
            self.executor,
            policy_config,
        ) = build_live_executor(
            private_root=private_root,
            base_url=base_url,
        )

        self.policy = PolicyController(
            policy_config
        )

        self.journal = SQLiteJournal(
            self.root / "live_recovery.sqlite"
        )

        self.probes = LiveProbeSource(
            state=self.state,
            base_url=base_url,
            workload_path=(
                self.root / "witness_seed101.json"
            ),
        )

    def run(
        self,
        proposal: ActionProposal,
        *,
        incident_started_at,
        clean_witness_mae_seconds,
        clean_throughput_rps,
        dry_run=True,
    ):
        if proposal.synthetic:
            raise ValueError(
                "Synthetic proposals cannot enter "
                "the live workflow"
            )

        if proposal.context.experiment_arm == "TRACK_A":
            raise ValueError(
                "Historical localization proposals "
                "cannot execute live actions"
            )

        if (
            incident_started_at.tzinfo is None
            or incident_started_at.utcoffset() is None
        ):
            raise ValueError(
                "Incident timestamp must include timezone"
            )

        now = utc_now()

        if not (
            incident_started_at
            <= proposal.timestamp
            <= now
        ):
            raise ValueError(
                "Invalid incident or proposal timestamp"
            )

        if (
            not math.isfinite(clean_throughput_rps)
            or clean_throughput_rps <= 0
            or not math.isfinite(
                clean_witness_mae_seconds
            )
            or clean_witness_mae_seconds <= 0
        ):
            raise ValueError("Invalid clean baseline")

        if (
            self.probes.workload["seed"]
            != proposal.context.workload_seed
        ):
            raise ValueError("Workload seed mismatch")

        run_id = str(uuid4())

        output = (
            self.root
            / "live_workflows"
            / run_id
        )

        output.mkdir(
            parents=True,
            exist_ok=False,
        )

        report = {
            "run_id": run_id,
            "incident_id": proposal.context.incident_id,
            "action_id": proposal.action_id,
            "synthetic": False,
            "dry_run": dry_run,
            "started_at": now.isoformat(),
            "incident_started_at":
                incident_started_at.isoformat(),
            "policy_status": "NOT_EVALUATED",
            "execution_status": "NOT_STARTED",
            "mutation_state": "NOT_APPLIED",
            "configuration_restored": False,
            "service_verified": False,
            "formal_verification_status":
                "INCONCLUSIVE",
            "status": "UNRESOLVED",
            "reason_codes": [],
        }

        def finish(status, reason):
            report["status"] = status

            report["reason_codes"].append(
                reason
            )

            report["finished_at"] = (
                utc_now().isoformat()
            )

            save_json(
                output / "workflow_report.json",
                report,
            )

            return report

        save_record(
            output / "proposal.json",
            proposal,
        )

        target = proposal.action.target

        resource_key = (
            f"{target.namespace}/"
            f"{target.kind}/"
            f"{target.name}"
        )

        holder = f"live-workflow-{run_id}"

        config = self.probes.config

        lease_seconds = (
            config.sustained_recovery
            .serving_horizon_seconds
            + 900
        )

        try:
            with self.journal.lease(
                resource_key,
                holder,
                now=utc_now(),
                ttl_seconds=lease_seconds,
            ):
                previous = self.journal.execution(
                    proposal.idempotency_key
                )

                if previous is not None:
                    return finish(
                        "BLOCKED",
                        "ACTION_ALREADY_RECORDED",
                    )

                elapsed = (
                    utc_now() - incident_started_at
                ).total_seconds()

                if elapsed > min(
                    self.policy.config
                    .incident_deadline_seconds,
                    config.sustained_recovery
                    .serving_horizon_seconds,
                ):
                    return finish(
                        "BLOCKED",
                        "INCIDENT_DEADLINE_EXPIRED",
                    )

                if proposal.attempt > (
                    config.sustained_recovery
                    .maximum_repair_proposals
                ):
                    return finish(
                        "BLOCKED",
                        "REPAIR_BUDGET_EXCEEDED",
                    )

                checkpoint = self.state.snapshot(
                    proposal.context
                )

                save_record(
                    output / "checkpoint.json",
                    checkpoint,
                )

                decision = self.policy.evaluate(
                    proposal,
                    checkpoint,
                    evaluated_at=utc_now(),
                    incident_started_at=(
                        incident_started_at
                    ),
                )

                report["policy_status"] = (
                    decision.status
                )

                save_record(
                    output / "policy_decision.json",
                    decision,
                )

                if decision.status != "APPROVED":
                    report["reason_codes"].extend(
                        decision.reason_codes
                    )

                    return finish(
                        "REJECTED",
                        "POLICY_REJECTED",
                    )

                if fingerprint(
                    desired_identity(proposal.action)
                ) not in (
                    self.policy.config
                    .known_good_identity_digests
                ):
                    return finish(
                        "REJECTED",
                        "RECOVERY_IDENTITY_NOT_APPROVED",
                    )

                request = ExecutionRequest(
                    schema_version="1.0.0",
                    record_type="ExecutionRequest",
                    record_id=f"request-{run_id}",
                    context=proposal.context,
                    timestamp=utc_now(),
                    source="live-recovery-workflow",
                    synthetic=False,
                    proposal=proposal,
                    authorization=decision,
                    checkpoint=checkpoint,
                    dry_run=dry_run,
                )

                save_record(
                    output / "execution_request.json",
                    request,
                )

                preflight = self.executor.preflight(
                    request
                )

                save_record(
                    output / "preflight.json",
                    preflight,
                )

                if preflight.status != "READY":
                    report["reason_codes"].extend(
                        preflight.reason_codes
                    )

                    return finish(
                        "BLOCKED",
                        "PREFLIGHT_NOT_READY",
                    )

                if utc_now() >= decision.expires_at:
                    return finish(
                        "BLOCKED",
                        "AUTHORIZATION_EXPIRED",
                    )

                if not self.journal.record_intent(
                    request
                ):
                    return finish(
                        "BLOCKED",
                        "EXISTING_EXECUTION_INTENT",
                    )

                report["execution_status"] = (
                    "IN_PROGRESS"
                )

                report["mutation_state"] = "UNKNOWN"

                save_json(
                    output / "workflow_report.json",
                    report,
                )

                execution = self.executor.execute(
                    request
                )

                if (
                    execution.request_digest
                    != fingerprint(request)
                    or execution.action_id
                    != proposal.action_id
                    or execution.proposal_id
                    != proposal.record_id
                    or execution.idempotency_key
                    != proposal.idempotency_key
                ):
                    return finish(
                        "UNRESOLVED",
                        "EXECUTION_RECORD_MISMATCH",
                    )

                self.journal.finish(
                    proposal.idempotency_key,
                    execution,
                )

                save_record(
                    output / "execution_result.json",
                    execution,
                )

                report["execution_status"] = (
                    execution.status
                )

                report["mutation_state"] = (
                    execution.mutation_state
                )

                if execution.status == "DRY_RUN":
                    return finish(
                        "DRY_RUN_COMPLETED",
                        "NO_LIVE_MUTATION",
                    )

                if execution.status != "APPLIED":
                    report["reason_codes"].extend(
                        execution.reason_codes
                    )

                    return finish(
                        "UNRESOLVED",
                        "RECOVERY_ACTION_NOT_APPLIED",
                    )

                if execution.after_snapshot is None:
                    return finish(
                        "UNRESOLVED",
                        "MISSING_RECOVERY_SNAPSHOT",
                    )

                report["configuration_restored"] = (
                    execution.after_snapshot.identity
                    == desired_identity(
                        proposal.action
                    )
                )

                if not report["configuration_restored"]:
                    return finish(
                        "UNRESOLVED",
                        "RECOVERY_IDENTITY_MISMATCH",
                    )

                save_json(
                    output / "workflow_report.json",
                    report,
                )

                verification = (
                    self.probes.collect_after_execution(
                        execution,
                        proposal,
                        output / "verification",
                        clean_witness_mae_seconds=(
                            clean_witness_mae_seconds
                        ),
                        clean_throughput_rps=(
                            clean_throughput_rps
                        ),
                    )
                )

                report["operational_status"] = (
                    verification["operational_status"]
                )

                report["formal_verification_status"] = (
                    verification[
                        "formal_verification_status"
                    ]
                )

                report["verification_report"] = (
                    "verification/verification_report.json"
                )

                elapsed = (
                    utc_now() - incident_started_at
                ).total_seconds()

                report["elapsed_seconds"] = elapsed

                if elapsed > (
                    config.sustained_recovery
                    .serving_horizon_seconds
                ):
                    return finish(
                        "UNRESOLVED",
                        "RECOVERY_HORIZON_EXCEEDED",
                    )

                if (
                    verification["operational_status"]
                    != "PASS"
                    or verification[
                        "formal_verification_status"
                    ] == "FAIL"
                ):
                    return finish(
                        "UNRESOLVED",
                        "RECOVERY_VERIFICATION_FAILED",
                    )

                if verification.get("service_verified") and report["formal_verification_status"] == "PASS":
                    report["service_verified"] = True
                    return finish("VERIFIED_RECOVERY", "INDEPENDENT_VERIFICATION_PASS")

                return finish(
                    "RECOVERY_APPLIED_UNVERIFIED",
                    "FORMAL_VERIFICATION_INCOMPLETE",
                )

        except Exception as error:
            report["error_type"] = (
                type(error).__name__
            )

            return finish(
                "UNRESOLVED",
                "WORKFLOW_EXCEPTION",
            )


def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Execute an authorized recovery workflow"
    )

    parser.add_argument(
        "--proposal",
        required=True,
    )

    parser.add_argument(
        "--incident-started-at",
        required=True,
    )

    parser.add_argument(
        "--clean-mae",
        type=float,
        required=True,
    )

    parser.add_argument(
        "--clean-throughput",
        type=float,
        required=True,
    )

    parser.add_argument(
        "--private-root",
        default="load_testing/private",
    )

    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Explicitly permit a live Kubernetes mutation",
    )

    args = parser.parse_args()

    proposal = ActionProposal.model_validate_json(
        Path(args.proposal).read_text(
            encoding="utf-8"
        )
    )

    incident_started_at = datetime.fromisoformat(
        args.incident_started_at.replace(
            "Z",
            "+00:00",
        )
    )

    workflow = LiveRecoveryWorkflow(
        private_root=args.private_root,
        base_url=args.base_url,
    )

    report = workflow.run(
        proposal,
        incident_started_at=incident_started_at,
        clean_witness_mae_seconds=args.clean_mae,
        clean_throughput_rps=args.clean_throughput,
        dry_run=not args.apply,
    )

    print(
        json.dumps(
            report,
            indent=2,
            allow_nan=False,
        )
    )

    if report["status"] not in (
        "DRY_RUN_COMPLETED",
        "RECOVERY_APPLIED_UNVERIFIED",
        "VERIFIED_RECOVERY",
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
