"""Provider-independent interfaces owned by Member 1."""

from typing import Protocol

from verimlops.contracts.actions import (
    ActionExecutionRecord,
    ActionProposal,
    ExecutionRequest,
    PreflightReport,
)
from verimlops.contracts.incidents import IncidentBundle, RankedDiagnosis
from verimlops.contracts.probes import ProbeWindow


class Proposer(Protocol):
    def diagnose(self, incident: IncidentBundle) -> RankedDiagnosis: ...

    def propose(self, incident: IncidentBundle, diagnosis: RankedDiagnosis) -> ActionProposal: ...


class Executor(Protocol):
    def preflight(self, request: ExecutionRequest) -> PreflightReport: ...

    def execute(self, request: ExecutionRequest) -> ActionExecutionRecord: ...


class ProbeSource(Protocol):
    def window(self, window_id: str) -> ProbeWindow: ...
