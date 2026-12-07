"""Deterministic multi-provider aggregation with no LLM judge."""

from collections import Counter, defaultdict
from statistics import mean

from verimlops.agents.models import AgentAction, AgentCandidate, AgentDecision

ACTION_ORDER: tuple[AgentAction, ...] = (
    "ROUTE_TO_APPROVED_MODEL_REVISION",
    "RESTORE_APPROVED_CONFIGURATION",
    "ROLLBACK_APPROVED_DEPLOYMENT",
    "RESTART_APPROVED_WORKLOAD",
)


def aggregate_decisions(decisions: tuple[AgentDecision, ...]) -> AgentDecision:
    if not decisions:
        raise ValueError("At least one provider decision is required")

    votes = Counter(item.recommended_action for item in decisions)
    action = min(
        ACTION_ORDER, key=lambda candidate: (-votes[candidate], ACTION_ORDER.index(candidate))
    )

    scores: dict[tuple[str, str | None, str], float] = defaultdict(float)
    confidences: dict[tuple[str, str | None, str], list[float]] = defaultdict(list)
    examples: dict[tuple[str, str | None, str], AgentCandidate] = {}
    supporters: Counter[tuple[str, str | None, str]] = Counter()
    for decision in decisions:
        for rank, candidate in enumerate(decision.candidates, start=1):
            key = (candidate.entity_kind, candidate.namespace, candidate.entity_id)
            scores[key] += 1.0 / rank
            supporters[key] += 1
            examples[key] = candidate
            if candidate.confidence is not None:
                confidences[key].append(candidate.confidence)

    ordered = sorted(scores, key=lambda key: (-scores[key], -supporters[key], key))[:20]
    candidates = tuple(
        AgentCandidate(
            entity_kind=examples[key].entity_kind,
            entity_id=examples[key].entity_id,
            namespace=examples[key].namespace,
            confidence=mean(confidences[key]) if confidences[key] else None,
            explanation=(
                f"Supported by {supporters[key]} of {len(decisions)} provider decisions; "
                f"aggregate reciprocal-rank score {scores[key]:.3f}."
            ),
        )
        for key in ordered
    )
    evidence_ids = tuple(sorted({evidence for item in decisions for evidence in item.evidence_ids}))
    vote_summary = ", ".join(f"{name}={votes[name]}" for name in ACTION_ORDER if votes[name])
    return AgentDecision(
        candidates=candidates,
        evidence_ids=evidence_ids,
        recommended_action=action,
        rationale=f"Deterministic provider vote selected {action}; votes: {vote_summary}.",
    )
