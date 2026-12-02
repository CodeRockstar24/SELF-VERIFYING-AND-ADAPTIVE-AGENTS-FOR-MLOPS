"""Bounded recovery state machine using typed dependencies and durable intent."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from verimlops.adapters.protocols import Executor
from verimlops.contracts.actions import (
    ActionExecutionRecord,
    ActionProposal,
    ExecutionRequest,
    PolicyDecision,
    StateSnapshot,
)
from verimlops.contracts.outcomes import CompensationPlan, RecoveryOutcome, VerificationDecision
from verimlops.contracts.probes import ProbeWindow
from verimlops.controller.journal import LeaseUnavailableError, SQLiteJournal
from verimlops.controller.policy import PolicyController
from verimlops.recovery.compensation import build_compensation
from verimlops.verification.engine import IndependentVerifier


@dataclass(frozen=True)
class ControllerResult:
    policy_decision: PolicyDecision | None
    executions: tuple[ActionExecutionRecord, ...]
    verification: VerificationDecision | None
    compensation: CompensationPlan | None
    outcome: RecoveryOutcome


class RecoveryController:
    def __init__(
        self,
        policy: PolicyController,
        verifier: IndependentVerifier,
        executor: Executor,
        journal: SQLiteJournal,
    ) -> None:
        self.policy = policy
        self.verifier = verifier
        self.executor = executor
        self.journal = journal

    def run(
        self,
        proposal: ActionProposal,
        checkpoint: StateSnapshot,
        windows: tuple[ProbeWindow, ...],
        soak: ProbeWindow,
        *,
        evaluated_at: datetime,
        clean_witness_mae_seconds: float,
        clean_throughput_rps: float,
        compensation_windows: tuple[ProbeWindow, ...] | None = None,
        compensation_soak: ProbeWindow | None = None,
        dry_run: bool = False,
    ) -> ControllerResult:
        resource_key = (
            f"{checkpoint.resource.namespace}/{checkpoint.resource.kind}/{checkpoint.resource.name}"
        )
        holder = f"controller:{proposal.context.incident_id}"
        try:
            with self.journal.lease(resource_key, holder, now=evaluated_at):
                return self._run_locked(
                    proposal,
                    checkpoint,
                    windows,
                    soak,
                    evaluated_at=evaluated_at,
                    clean_witness_mae_seconds=clean_witness_mae_seconds,
                    clean_throughput_rps=clean_throughput_rps,
                    compensation_windows=compensation_windows,
                    compensation_soak=compensation_soak,
                    dry_run=dry_run,
                )
        except LeaseUnavailableError:
            outcome = self._outcome(
                proposal,
                evaluated_at,
                status="ESCALATED",
                reason="WORKLOAD_LEASE_UNAVAILABLE",
            )
            return ControllerResult(None, (), None, None, outcome)

    def _run_locked(
        self,
        proposal: ActionProposal,
        checkpoint: StateSnapshot,
        windows: tuple[ProbeWindow, ...],
        soak: ProbeWindow,
        *,
        evaluated_at: datetime,
        clean_witness_mae_seconds: float,
        clean_throughput_rps: float,
        compensation_windows: tuple[ProbeWindow, ...] | None,
        compensation_soak: ProbeWindow | None,
        dry_run: bool,
    ) -> ControllerResult:
        decision = self.policy.evaluate(
            proposal,
            checkpoint,
            evaluated_at=checkpoint.timestamp,
            incident_started_at=proposal.timestamp,
        )
        if decision.status != "APPROVED":
            outcome = self._outcome(
                proposal,
                evaluated_at,
                status="REJECTED_BY_POLICY",
                reason=decision.reason_codes[0],
            )
            return ControllerResult(decision, (), None, None, outcome)

        request = ExecutionRequest(
            schema_version="1.0.0",
            record_type="ExecutionRequest",
            record_id=f"execution-request-{proposal.action_id}",
            context=proposal.context,
            timestamp=checkpoint.timestamp,
            source="independent-recovery-controller",
            synthetic=proposal.synthetic,
            proposal=proposal,
            authorization=decision,
            checkpoint=checkpoint,
            dry_run=dry_run,
        )
        preflight = self.executor.preflight(request)
        if preflight.status != "READY":
            outcome = self._outcome(
                proposal, evaluated_at, status="CONFLICT", reason=preflight.reason_codes[0]
            )
            return ControllerResult(decision, (), None, None, outcome)

        execution = self._execute_once(request)
        if execution.status != "APPLIED":
            terminal = "CONFLICT" if execution.status == "CONFLICT" else "UNRESOLVED"
            outcome = self._outcome(
                proposal, evaluated_at, status=terminal, reason=execution.reason_codes[0]
            )
            return ControllerResult(decision, (execution,), None, None, outcome)

        verification = self.verifier.evaluate_sustained(
            windows,
            soak,
            evaluated_at=soak.timestamp,
            clean_witness_mae_seconds=clean_witness_mae_seconds,
            clean_throughput_rps=clean_throughput_rps,
        )
        if verification.status == "PASS":
            outcome = self._outcome(
                proposal,
                evaluated_at,
                status="VERIFIED_RECOVERY",
                reason="INDEPENDENT_VERIFICATION_PASS",
                verification=verification,
                service_verified=True,
            )
            return ControllerResult(decision, (execution,), verification, None, outcome)

        if (
            execution.after_snapshot is None
            or compensation_windows is None
            or compensation_soak is None
        ):
            outcome = self._outcome(
                proposal,
                evaluated_at,
                status="UNRESOLVED",
                reason="COMPENSATION_EVIDENCE_UNAVAILABLE",
                verification=verification,
            )
            return ControllerResult(decision, (execution,), verification, None, outcome)

        plan, compensation_proposal = build_compensation(
            proposal,
            execution.after_snapshot,
            checkpoint,
            created_at=soak.timestamp,
            policy_version=self.policy.config.policy_version,
        )
        compensation_decision = self.policy.evaluate(
            compensation_proposal,
            execution.after_snapshot,
            evaluated_at=soak.timestamp,
            incident_started_at=proposal.timestamp,
        )
        if compensation_decision.status != "APPROVED":
            outcome = self._outcome(
                proposal,
                evaluated_at,
                status="ESCALATED",
                reason="COMPENSATION_REJECTED",
                verification=verification,
            )
            return ControllerResult(decision, (execution,), verification, plan, outcome)

        compensation_request = ExecutionRequest(
            schema_version="1.0.0",
            record_type="ExecutionRequest",
            record_id=f"execution-request-{compensation_proposal.action_id}",
            context=proposal.context,
            timestamp=soak.timestamp,
            source="independent-recovery-controller",
            synthetic=proposal.synthetic,
            proposal=compensation_proposal,
            authorization=compensation_decision,
            checkpoint=execution.after_snapshot,
            dry_run=False,
        )
        compensation_execution = self._execute_once(compensation_request)
        executions = (execution, compensation_execution)
        restored = (
            compensation_execution.after_snapshot is not None
            and compensation_execution.after_snapshot.identity == checkpoint.identity
        )
        if compensation_execution.status != "APPLIED" or not restored:
            outcome = self._outcome(
                proposal,
                evaluated_at,
                status="UNRESOLVED",
                reason="COMPENSATION_FAILED",
                verification=verification,
                configuration_restored=False,
            )
            return ControllerResult(decision, executions, verification, plan, outcome)

        compensation_verification = self.verifier.evaluate_sustained(
            compensation_windows,
            compensation_soak,
            evaluated_at=compensation_soak.timestamp,
            clean_witness_mae_seconds=clean_witness_mae_seconds,
            clean_throughput_rps=clean_throughput_rps,
        )
        if compensation_verification.status == "PASS":
            outcome = self._outcome(
                proposal,
                evaluated_at,
                status="VERIFIED_FALLBACK",
                reason="KNOWN_GOOD_FALLBACK_VERIFIED",
                verification=compensation_verification,
                service_verified=True,
                configuration_restored=True,
            )
        else:
            outcome = self._outcome(
                proposal,
                evaluated_at,
                status="RESTORED_CONFIGURATION",
                reason="CONFIGURATION_RESTORED_SERVICE_UNHEALTHY",
                verification=compensation_verification,
                configuration_restored=True,
            )
        return ControllerResult(decision, executions, compensation_verification, plan, outcome)

    def _execute_once(self, request: ExecutionRequest) -> ActionExecutionRecord:
        created = self.journal.record_intent(request)
        if not created:
            existing = self.journal.execution(request.proposal.idempotency_key)
            if existing is not None:
                return existing
        result = self.executor.execute(request)
        self.journal.finish(request.proposal.idempotency_key, result)
        return result

    @staticmethod
    def _outcome(
        proposal: ActionProposal,
        at: datetime,
        *,
        status: str,
        reason: str,
        verification: VerificationDecision | None = None,
        service_verified: bool = False,
        configuration_restored: bool | None = None,
    ) -> RecoveryOutcome:
        return RecoveryOutcome.model_validate(
            {
                "schema_version": "1.0.0",
                "record_type": "RecoveryOutcome",
                "record_id": f"outcome-{proposal.action_id}-{status.lower()}",
                "context": proposal.context,
                "timestamp": at,
                "source": "independent-recovery-controller",
                "synthetic": proposal.synthetic,
                "status": status,
                "configuration_restored": configuration_restored,
                "service_verified": service_verified,
                "verification": verification,
                "reason_codes": (reason,),
            }
        )
