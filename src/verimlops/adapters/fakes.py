"""Deterministic synthetic adapters for contract/integration development only."""

from dataclasses import dataclass, field
from datetime import timedelta

from verimlops.contracts.actions import (
    ActionExecutionRecord,
    ActionProposal,
    ExecutionRequest,
    PreflightReport,
    StateSnapshot,
    desired_identity,
)
from verimlops.contracts.common import fingerprint
from verimlops.contracts.incidents import IncidentBundle, RankedDiagnosis
from verimlops.contracts.probes import ProbeWindow


@dataclass(frozen=True)
class StaticProposer:
    diagnosis: RankedDiagnosis
    proposal: ActionProposal

    def diagnose(self, incident: IncidentBundle) -> RankedDiagnosis:
        if not incident.synthetic:
            raise ValueError("StaticProposer is synthetic-only")
        if self.diagnosis.context != incident.context:
            raise ValueError("Diagnosis belongs to another episode")
        return self.diagnosis

    def propose(self, incident: IncidentBundle, diagnosis: RankedDiagnosis) -> ActionProposal:
        if diagnosis != self.diagnosis or self.proposal.context != incident.context:
            raise ValueError("Proposal context does not match diagnostic episode")
        available = {item.evidence_id for item in incident.evidence}
        if not set(self.proposal.evidence_ids).issubset(available):
            raise ValueError("Proposal cites unavailable evidence")
        return self.proposal


@dataclass
class InMemoryExecutor:
    """A fake typed executor; it never invokes a shell or Kubernetes API."""

    state: StateSnapshot
    results: dict[str, ActionExecutionRecord] = field(default_factory=dict)

    def preflight(self, request: ExecutionRequest) -> PreflightReport:
        same = (
            self.state.record_id == request.checkpoint.record_id
            and self.state.identity == request.checkpoint.identity
        )
        return PreflightReport(
            schema_version="1.0.0",
            record_type="PreflightReport",
            record_id=f"preflight-{request.record_id}",
            context=request.context,
            timestamp=request.timestamp,
            source="synthetic-executor",
            synthetic=True,
            action_id=request.proposal.action_id,
            status="READY" if same else "CONFLICT",
            reason_codes=("PREFLIGHT_READY",) if same else ("STATE_CONFLICT",),
        )

    def execute(self, request: ExecutionRequest) -> ActionExecutionRecord:
        key = request.proposal.idempotency_key
        if key in self.results:
            return self.results[key]
        if self.preflight(request).status != "READY":
            result = self._result(request, "CONFLICT", "NOT_APPLIED", None, "STATE_CONFLICT")
        elif request.dry_run:
            result = self._result(request, "DRY_RUN", "NOT_APPLIED", None, "DRY_RUN_OK")
        else:
            new_state = self.state.model_copy(
                update={
                    "record_id": f"state-after-{request.proposal.action_id}",
                    "timestamp": request.timestamp,
                    "source": "synthetic-executor",
                    "identity": desired_identity(request.proposal.action),
                    "resource_version": f"rv-{self.state.generation + 1}",
                    "generation": self.state.generation + 1,
                    "observed_generation": self.state.generation + 1,
                }
            )
            StateSnapshot.model_validate(new_state)
            self.state = new_state
            result = self._result(request, "APPLIED", "APPLIED", new_state, "SYNTHETIC_APPLIED")
        self.results[key] = result
        return result

    @staticmethod
    def _result(
        request: ExecutionRequest,
        status: str,
        mutation: str,
        state: StateSnapshot | None,
        reason: str,
    ) -> ActionExecutionRecord:
        return ActionExecutionRecord.model_validate(
            {
                "schema_version": "1.0.0",
                "record_type": "ActionExecutionRecord",
                "record_id": f"execution-{request.record_id}",
                "context": request.context,
                "timestamp": request.timestamp + timedelta(seconds=2),
                "source": "synthetic-executor",
                "synthetic": True,
                "action_id": request.proposal.action_id,
                "proposal_id": request.proposal.record_id,
                "idempotency_key": request.proposal.idempotency_key,
                "request_digest": fingerprint(request),
                "started_at": request.timestamp,
                "finished_at": request.timestamp + timedelta(seconds=2),
                "status": status,
                "mutation_state": mutation,
                "before_snapshot_id": request.checkpoint.record_id,
                "after_snapshot": state,
                "reason_codes": (reason,),
            }
        )


@dataclass(frozen=True)
class InMemoryProbeSource:
    windows: dict[str, ProbeWindow]

    def window(self, window_id: str) -> ProbeWindow:
        try:
            return self.windows[window_id]
        except KeyError as exc:
            raise LookupError(f"Unknown synthetic window: {window_id}") from exc
