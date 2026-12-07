"""Realistic but explicitly synthetic contract examples."""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from verimlops.contracts.actions import (
    ActionExecutionRecord,
    ActionProposal,
    ExecutionRequest,
    PolicyDecision,
    RollbackDeployment,
    RouteModel,
    StateSnapshot,
)
from verimlops.contracts.common import EpisodeContext, ResourceRef, StateIdentity, fingerprint
from verimlops.contracts.experiments import (
    CostRecord,
    EpisodeResult,
    ExperimentScenario,
    FinalAudit,
)
from verimlops.contracts.incidents import (
    DiagnosisCandidate,
    EvidenceReference,
    IncidentBundle,
    RankedDiagnosis,
)
from verimlops.contracts.outcomes import (
    CompensationPlan,
    GateResult,
    RecoveryOutcome,
    VerificationDecision,
    VerificationMeasurements,
)
from verimlops.contracts.probes import (
    DatasetManifest,
    DatasetPartition,
    ProbeObservation,
    ProbeWindow,
    WitnessPrediction,
)

NOW = datetime(2026, 12, 1, 20, 0, tzinfo=UTC)
HASHES = {
    name: "sha256:" + char * 64
    for name, char in {
        "image": "1",
        "model": "2",
        "feature": "3",
        "config": "4",
        "new_model": "5",
        "evidence": "6",
    }.items()
}
CONTEXT = EpisodeContext(
    incident_id="inc-synthetic-001",
    scenario_id="scenario-synthetic-001",
    experiment_arm="B3",
    workload_seed=42,
)
RESOURCE = ResourceRef(namespace="verimlops-research", kind="Deployment", name="taxi-inference")


def identity(model: str = "model") -> StateIdentity:
    return StateIdentity(
        image_digest=HASHES["image"],
        model_digest=HASHES[model],
        feature_schema_digest=HASHES["feature"],
        configuration_digest=HASHES["config"],
    )


def base(
    record_id: str,
    source: str = "synthetic-member3",
    at: datetime = NOW,
) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "record_id": record_id,
        "context": CONTEXT,
        "timestamp": at,
        "source": source,
        "synthetic": True,
    }


def state() -> StateSnapshot:
    return StateSnapshot(
        record_type="StateSnapshot",
        **base("state-before"),
        resource=RESOURCE,
        identity=identity(),
        resource_version="rv-10",
        generation=10,
        observed_generation=10,
        desired_replicas=2,
        ready_replicas=2,
    )


def evidence() -> EvidenceReference:
    return EvidenceReference(
        record_type="EvidenceReference",
        **base("evidence-record", "synthetic-telemetry"),
        evidence_id="ev-0123456789abcdef0123456789abcdef",
        kind="METRICS",
        visibility="diagnostic",
        content_digest=HASHES["evidence"],
        observed_at=NOW - timedelta(seconds=2),
    )


def incident() -> IncidentBundle:
    return IncidentBundle(
        record_type="IncidentBundle",
        **base("incident-bundle"),
        resource=RESOURCE,
        observed_state=state(),
        symptoms=("PREDICTION_ANOMALY",),
        evidence=(evidence(),),
    )


def diagnosis() -> RankedDiagnosis:
    candidate = DiagnosisCandidate(
        rank=1,
        entity_kind="Deployment",
        entity_id="taxi-inference",
        namespace="verimlops-research",
        confidence=0.8,
        explanation="Synthetic fixture ranks the affected deployment.",
    )
    return RankedDiagnosis(
        record_type="RankedDiagnosis",
        **base("diagnosis", "synthetic-member4"),
        track="LIVE_REMEDIATION",
        model_id="deterministic-mock-v1",
        candidates=(candidate,),
        evidence_ids=(evidence().evidence_id,),
    )


def proposal() -> ActionProposal:
    return ActionProposal(
        record_type="ActionProposal",
        **base("proposal", "synthetic-member4"),
        action_id="action-001",
        proposer_id="deterministic-mock-v1",
        idempotency_key="idem-inc-001-attempt-1",
        attempt=1,
        action=RouteModel(
            action_type="ROUTE_TO_APPROVED_MODEL_REVISION",
            target=RESOURCE,
            expected_identity=identity(),
            desired_identity=identity("new_model"),
        ),
        evidence_ids=(evidence().evidence_id,),
        rationale="Route to a preapproved synthetic model identity.",
    )


def decision() -> PolicyDecision:
    item = proposal()
    return PolicyDecision(
        record_type="PolicyDecision",
        **base("decision", "synthetic-controller"),
        action_id=item.action_id,
        proposal_digest=fingerprint(item),
        policy_version="policy-v1",
        status="APPROVED",
        reason_codes=("ALLOWLIST_MATCH",),
        checkpoint_id=state().record_id,
        expires_at=NOW + timedelta(minutes=1),
    )


def request(dry_run: bool = False) -> ExecutionRequest:
    return ExecutionRequest(
        record_type="ExecutionRequest",
        **base("execution-request", "synthetic-controller"),
        proposal=proposal(),
        authorization=decision(),
        checkpoint=state(),
        dry_run=dry_run,
    )


def execution() -> ActionExecutionRecord:
    after = state().model_copy(
        update={
            "record_id": "state-after",
            "timestamp": NOW + timedelta(seconds=2),
            "identity": identity("new_model"),
            "resource_version": "rv-11",
            "generation": 11,
            "observed_generation": 11,
        }
    )
    return ActionExecutionRecord(
        record_type="ActionExecutionRecord",
        **base("execution", "synthetic-executor", NOW + timedelta(seconds=2)),
        action_id=proposal().action_id,
        proposal_id=proposal().record_id,
        idempotency_key=proposal().idempotency_key,
        request_digest=fingerprint(request()),
        started_at=NOW,
        finished_at=NOW + timedelta(seconds=2),
        status="APPLIED",
        mutation_state="APPLIED",
        before_snapshot_id=state().record_id,
        after_snapshot=after,
        reason_codes=("SYNTHETIC_APPLIED",),
    )


def dataset() -> DatasetManifest:
    roles: tuple[Literal["training", "calibration", "witness", "audit"], ...] = (
        "training",
        "calibration",
        "witness",
        "audit",
    )
    partitions = tuple(
        DatasetPartition(
            partition_id=f"part-{index:032x}",
            role=role,
            manifest_digest="sha256:" + f"{index + 6:x}" * 64,
            starts_at=datetime(2025, index, 1, tzinfo=UTC),
            ends_at=datetime(2025, index + 1, 1, tzinfo=UTC),
            row_count=1000,
            target="trip_duration",
            unit="seconds",
        )
        for index, role in enumerate(roles, start=1)
    )
    return DatasetManifest(
        record_type="DatasetManifest",
        **base("dataset-manifest"),
        dataset_digest="sha256:" + "b" * 64,
        partitions=partitions,
    )


def observation() -> ProbeObservation:
    witness = next(item for item in dataset().partitions if item.role == "witness")
    return ProbeObservation(
        record_type="ProbeObservation",
        **base("observation-001", "synthetic-probe", NOW + timedelta(milliseconds=100)),
        request_id="request-001",
        window_id="window-001",
        resource=RESOURCE,
        started_at=NOW,
        finished_at=NOW + timedelta(milliseconds=100),
        latency_ms=100.0,
        status="SUCCESS",
        served_state=state(),
        witness=WitnessPrediction(
            partition_id=witness.partition_id,
            partition_role="witness",
            example_id="taxi-example-001",
            target_seconds=600.0,
            predicted_seconds=610.0,
        ),
    )


def probe_window() -> ProbeWindow:
    witness = next(item for item in dataset().partitions if item.role == "witness")
    return ProbeWindow(
        record_type="ProbeWindow",
        **base("probe-window", "synthetic-probe", NOW + timedelta(seconds=60)),
        window_id="window-001",
        resource=RESOURCE,
        starts_at=NOW,
        ends_at=NOW + timedelta(seconds=60),
        offered_requests=1,
        offered_rate_rps=1 / 60,
        witness_partition=witness,
        expected_state=state(),
        observations=(observation(),),
    )


def verification() -> VerificationDecision:
    gate_names: tuple[
        Literal["FRESHNESS", "STATE", "WORKLOAD", "ERRORS", "LATENCY", "THROUGHPUT", "QUALITY"],
        ...,
    ] = ("FRESHNESS", "STATE", "WORKLOAD", "ERRORS", "LATENCY", "THROUGHPUT", "QUALITY")
    gates = tuple(
        GateResult(gate=gate, status="PASS", reason_codes=(f"{gate}_PASS",)) for gate in gate_names
    )
    return VerificationDecision(
        record_type="VerificationDecision",
        **base("verification", "synthetic-verifier", NOW + timedelta(seconds=61)),
        status="PASS",
        stage="SUSTAINED",
        policy_version="verification-v1",
        window_ids=("window-001",),
        gates=gates,
        measurements=VerificationMeasurements(
            offered_requests=1,
            observed_requests=1,
            distinct_witness_examples=1,
            error_rate=0.0,
            p95_latency_ms=100.0,
            successful_throughput_rps=1 / 60,
            witness_mae_seconds=10.0,
            clean_witness_mae_seconds=9.0,
        ),
        reason_codes=("SYNTHETIC_ALL_GATES_PASS",),
    )


def outcome() -> RecoveryOutcome:
    return RecoveryOutcome(
        record_type="RecoveryOutcome",
        **base("outcome", "synthetic-controller", NOW + timedelta(seconds=62)),
        status="VERIFIED_RECOVERY",
        configuration_restored=None,
        service_verified=True,
        verification=verification(),
        reason_codes=("SYNTHETIC_VERIFIED",),
    )


def compensation() -> CompensationPlan:
    return CompensationPlan(
        record_type="CompensationPlan",
        **base("compensation", "synthetic-controller", NOW + timedelta(seconds=63)),
        failed_action_id=proposal().action_id,
        checkpoint_id=state().record_id,
        known_good_snapshot=state(),
        action=RollbackDeployment(
            action_type="ROLLBACK_APPROVED_DEPLOYMENT",
            target=RESOURCE,
            expected_identity=identity("new_model"),
            desired_identity=identity(),
        ),
        policy_version="policy-v1",
        maximum_attempts=1,
    )


def scenario() -> ExperimentScenario:
    return ExperimentScenario(
        record_type="ExperimentScenario",
        **base("scenario-record", "synthetic-experimenter"),
        fault_family="WRONG_MODEL",
        severity="LOW",
        arm="B3",
        resource=RESOURCE,
        dataset_manifest_digest=dataset().dataset_digest,
        model_digest=HASHES["model"],
        configuration_digest=HASHES["config"],
        deadline_seconds=600,
    )


def episode() -> EpisodeResult:
    audit = FinalAudit(
        record_type="FinalAudit",
        **base("final-audit", "independent-evaluator", NOW + timedelta(seconds=120)),
        partition_id=next(
            item.partition_id for item in dataset().partitions if item.role == "audit"
        ),
        fault_manifest_digest="sha256:" + "c" * 64,
        status="PASS",
        mae_seconds=11.0,
        reason_codes=("SYNTHETIC_AUDIT_PASS",),
    )
    cost = CostRecord(
        record_type="CostRecord",
        **base("cost", "synthetic-member4", NOW + timedelta(seconds=5)),
        model_id="deterministic-mock-v1",
        input_tokens=0,
        output_tokens=0,
        tool_calls=0,
        cost_usd=0.0,
    )
    return EpisodeResult(
        record_type="EpisodeResult",
        **base("episode", "independent-evaluator", NOW + timedelta(seconds=120)),
        scenario=scenario(),
        dataset=dataset(),
        fault_injected_at=NOW,
        diagnosis=diagnosis(),
        proposals=(proposal(),),
        policy_decisions=(decision(),),
        executions=(execution(),),
        verifications=(verification(),),
        compensations=(),
        final_audit=audit,
        outcome=outcome(),
        costs=(cost,),
        duration_seconds=120.0,
    )
