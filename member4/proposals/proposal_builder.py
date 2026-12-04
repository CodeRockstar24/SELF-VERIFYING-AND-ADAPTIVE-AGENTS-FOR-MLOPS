from hashlib import sha256

from pydantic import TypeAdapter
from verimlops.contracts.actions import Action, ActionProposal
from verimlops.contracts.common import fingerprint
from verimlops.contracts.incidents import IncidentBundle, RankedDiagnosis

from member4.diagnosis.single_agent import validate_evidence


def build_proposal(
    incident: IncidentBundle,
    diagnosis: RankedDiagnosis,
    action: Action,
    *,
    attempt: int = 1,
) -> ActionProposal:
    """Turn a trusted integration-supplied action into Member 1's proposal envelope."""
    incident = IncidentBundle.model_validate(incident)
    diagnosis = RankedDiagnosis.model_validate(diagnosis)
    action = TypeAdapter(Action).validate_python(action)
    if (
        diagnosis.track != "LIVE_REMEDIATION"
        or diagnosis.context != incident.context
        or diagnosis.synthetic != incident.synthetic
        or diagnosis.timestamp < incident.timestamp
    ):
        raise ValueError("Diagnosis does not match the incident")
    validate_evidence(incident, diagnosis.evidence_ids)

    candidate = diagnosis.candidates[0]
    if (candidate.entity_kind, candidate.namespace, candidate.entity_id) != (
        incident.resource.kind, incident.resource.namespace, incident.resource.name
    ):
        raise ValueError("Top diagnosis does not identify the incident deployment")
    if action.target != incident.resource or action.expected_identity != incident.observed_state.identity:
        raise ValueError("Proposed action does not match the observed deployment and identity")

    action_key = sha256(
        f"{fingerprint(incident)}:{fingerprint(action)}:{attempt}".encode()
    ).hexdigest()[:32]
    proposal_key = sha256(
        f"{action_key}:{fingerprint(diagnosis)}".encode()
    ).hexdigest()[:32]
    return ActionProposal(
        schema_version=incident.schema_version,
        record_type="ActionProposal",
        record_id=f"proposal-{proposal_key}",
        context=incident.context,
        timestamp=diagnosis.timestamp,
        source="member4",
        synthetic=incident.synthetic,
        action_id=f"action-{action_key}",
        proposer_id=diagnosis.model_id,
        idempotency_key=f"idem-{action_key}",
        attempt=attempt,
        action=action,
        evidence_ids=diagnosis.evidence_ids,
        rationale=candidate.explanation,
    )
