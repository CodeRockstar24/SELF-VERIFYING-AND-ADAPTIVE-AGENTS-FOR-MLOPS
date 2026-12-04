from collections import defaultdict
from collections.abc import Mapping
from fractions import Fraction

from verimlops.contracts.incidents import DiagnosisCandidate, IncidentBundle, RankedDiagnosis

from member4.diagnosis.single_agent import DiagnosisReply, SingleAgent, ranked_diagnosis
from member4.providers.base import LLMResponse


def compare(
    incident: IncidentBundle,
    agents: tuple[SingleAgent, ...],
    *,
    diagnostic_artifacts: Mapping[str, bytes] | None = None,
) -> tuple[RankedDiagnosis, tuple[tuple[RankedDiagnosis, LLMResponse], ...]]:
    """Rank entities by summed reciprocal rank using a stable entity-key tie break."""
    if len(agents) < 2 or len({agent.model_id for agent in agents}) != len(agents):
        raise ValueError("Comparison requires at least two distinct agents")
    runs = tuple(
        agent.run(incident, diagnostic_artifacts=diagnostic_artifacts)
        for agent in sorted(agents, key=lambda agent: agent.model_id)
    )
    scores: dict[tuple[str, str, str], Fraction] = defaultdict(Fraction)
    representatives: dict[tuple[str, str, str], DiagnosisCandidate] = {}
    evidence_ids: set[str] = set()
    for diagnosis, _ in runs:
        evidence_ids.update(diagnosis.evidence_ids)
        for candidate in diagnosis.candidates:
            entity = (candidate.entity_kind, candidate.namespace or "", candidate.entity_id)
            scores[entity] += Fraction(1, candidate.rank)
            representatives.setdefault(entity, candidate)
    entities = sorted(scores, key=lambda entity: (-scores[entity], entity))[:20]
    candidates = tuple(
        representatives[entity].model_copy(update={"rank": rank, "confidence": None})
        for rank, entity in enumerate(entities, start=1)
    )
    aggregate = ranked_diagnosis(
        incident,
        "member4-reciprocal-rank",
        DiagnosisReply(candidates=candidates, evidence_ids=tuple(sorted(evidence_ids))),
        max(diagnosis.timestamp for diagnosis, _ in runs),
    )
    return aggregate, runs
