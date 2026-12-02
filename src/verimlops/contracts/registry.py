"""Contract registry used for deterministic schema export and validation."""

from pydantic import BaseModel

from verimlops.contracts.actions import (
    ActionExecutionRecord,
    ActionProposal,
    ExecutionRequest,
    PolicyDecision,
    StateSnapshot,
)
from verimlops.contracts.experiments import EpisodeResult, ExperimentScenario
from verimlops.contracts.incidents import EvidenceReference, IncidentBundle, RankedDiagnosis
from verimlops.contracts.outcomes import CompensationPlan, RecoveryOutcome, VerificationDecision
from verimlops.contracts.probes import DatasetManifest, ProbeObservation, ProbeWindow

CONTRACTS: dict[str, type[BaseModel]] = {
    model.__name__: model
    for model in (
        EvidenceReference,
        IncidentBundle,
        RankedDiagnosis,
        ActionProposal,
        PolicyDecision,
        StateSnapshot,
        ExecutionRequest,
        ActionExecutionRecord,
        DatasetManifest,
        ProbeObservation,
        ProbeWindow,
        VerificationDecision,
        CompensationPlan,
        RecoveryOutcome,
        ExperimentScenario,
        EpisodeResult,
    )
}
