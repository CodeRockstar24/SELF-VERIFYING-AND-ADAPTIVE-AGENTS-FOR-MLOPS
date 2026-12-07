"""Turn provider JSON into validated diagnoses and checkpoint-bound proposals."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from verimlops.agents.ensemble import aggregate_decisions
from verimlops.agents.models import AgentDecision, parse_decision
from verimlops.agents.prompting import build_prompt
from verimlops.agents.providers import LLMProvider, ProviderResponse
from verimlops.contracts.actions import (
    Action,
    ActionProposal,
    RestartWorkload,
    RestoreConfiguration,
    RollbackDeployment,
    RouteModel,
)
from verimlops.contracts.common import StateIdentity
from verimlops.contracts.incidents import DiagnosisCandidate, IncidentBundle, RankedDiagnosis


@dataclass(frozen=True)
class AgentRun:
    responses: tuple[ProviderResponse, ...]
    decisions: tuple[AgentDecision, ...]
    aggregate: AgentDecision
    diagnosis: RankedDiagnosis
    proposal: ActionProposal


def run_agent_pipeline(
    incident: IncidentBundle,
    providers: Sequence[LLMProvider],
    *,
    approved_identity: StateIdentity,
    evaluated_at: datetime,
    attempt: int = 1,
) -> AgentRun:
    if not providers:
        raise ValueError("At least one provider is required")
    prompt = build_prompt(incident)
    responses = tuple(provider.complete(prompt) for provider in providers)
    decisions = tuple(_validated_decision(response, incident) for response in responses)
    aggregate = aggregate_decisions(decisions)
    model_id = "ensemble-v1" if len(providers) > 1 else _identifier(responses[0].model_id)
    diagnosis = _diagnosis(incident, aggregate, model_id=model_id, evaluated_at=evaluated_at)
    proposal = _proposal(
        incident,
        aggregate,
        approved_identity=approved_identity,
        proposer_id=model_id,
        evaluated_at=evaluated_at,
        attempt=attempt,
    )
    return AgentRun(responses, decisions, aggregate, diagnosis, proposal)


def _validated_decision(response: ProviderResponse, incident: IncidentBundle) -> AgentDecision:
    decision = parse_decision(response.text)
    available = {item.evidence_id for item in incident.evidence}
    unknown = set(decision.evidence_ids) - available
    if unknown:
        raise ValueError(f"Provider cited unavailable evidence: {sorted(unknown)}")
    return decision


def _diagnosis(
    incident: IncidentBundle,
    decision: AgentDecision,
    *,
    model_id: str,
    evaluated_at: datetime,
) -> RankedDiagnosis:
    candidates = tuple(
        DiagnosisCandidate(
            rank=rank,
            entity_kind=item.entity_kind,
            entity_id=item.entity_id,
            namespace=item.namespace,
            confidence=item.confidence,
            explanation=item.explanation,
        )
        for rank, item in enumerate(decision.candidates, start=1)
    )
    return RankedDiagnosis(
        schema_version="1.0.0",
        record_type="RankedDiagnosis",
        record_id=f"diagnosis-{_token(incident.record_id, model_id)}",
        context=incident.context,
        timestamp=evaluated_at,
        source="member4-agent",
        synthetic=incident.synthetic,
        track="LIVE_REMEDIATION",
        model_id=model_id,
        candidates=candidates,
        evidence_ids=decision.evidence_ids,
    )


def _proposal(
    incident: IncidentBundle,
    decision: AgentDecision,
    *,
    approved_identity: StateIdentity,
    proposer_id: str,
    evaluated_at: datetime,
    attempt: int,
) -> ActionProposal:
    current = incident.observed_state.identity
    target = incident.resource
    if decision.recommended_action == "ROUTE_TO_APPROVED_MODEL_REVISION":
        action: Action = RouteModel(
            action_type=decision.recommended_action,
            target=target,
            expected_identity=current,
            desired_identity=approved_identity,
        )
    elif decision.recommended_action == "RESTORE_APPROVED_CONFIGURATION":
        action = RestoreConfiguration(
            action_type=decision.recommended_action,
            target=target,
            expected_identity=current,
            desired_identity=approved_identity,
        )
    elif decision.recommended_action == "ROLLBACK_APPROVED_DEPLOYMENT":
        action = RollbackDeployment(
            action_type=decision.recommended_action,
            target=target,
            expected_identity=current,
            desired_identity=approved_identity,
        )
    else:
        action = RestartWorkload(
            action_type="RESTART_APPROVED_WORKLOAD",
            target=target,
            expected_identity=current,
        )
    token = _token(
        incident.context.incident_id, proposer_id, str(attempt), decision.recommended_action
    )
    return ActionProposal(
        schema_version="1.0.0",
        record_type="ActionProposal",
        record_id=f"proposal-{token}",
        context=incident.context,
        timestamp=evaluated_at,
        source="member4-agent",
        synthetic=incident.synthetic,
        action_id=f"action-{token}",
        proposer_id=proposer_id,
        idempotency_key=f"idem-{token}",
        attempt=attempt,
        action=action,
        evidence_ids=decision.evidence_ids,
        rationale=decision.rationale,
    )


def _token(*values: str) -> str:
    return hashlib.sha256(":".join(values).encode("utf-8")).hexdigest()[:20]


def _identifier(value: str) -> str:
    cleaned = "".join(char if char.isalnum() or char in "_.:-" else "-" for char in value)
    return cleaned[:128] or "unknown-model"
