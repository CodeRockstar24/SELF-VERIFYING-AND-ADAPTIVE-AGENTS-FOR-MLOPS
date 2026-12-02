"""Exact episode-level metrics with explicit denominators and undefined rates."""

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from statistics import mean

from verimlops.contracts.experiments import EpisodeResult


@dataclass(frozen=True)
class EvaluationMetrics:
    faulty_episodes: int
    accepted_recoveries: int
    verified_recoveries: int
    false_acceptances: int
    verified_recovery_rate: float | None
    false_acceptance_rate: float | None
    restricted_recovery_time_seconds: float | None
    configuration_restorations: int
    healthy_compensations: int
    inconclusive_verifications: int
    total_cost_usd: float

    def to_dict(self) -> dict[str, int | float | None]:
        return asdict(self)


def evaluate_episodes(
    episodes: Iterable[EpisodeResult], *, horizon_seconds: float
) -> EvaluationMetrics:
    records = tuple(episodes)
    faulty = tuple(item for item in records if item.scenario.fault_family != "HEALTHY_CONTROL")
    accepted = tuple(item for item in faulty if item.outcome.service_verified)
    verified = tuple(
        item for item in faulty if item.outcome.status in {"VERIFIED_RECOVERY", "VERIFIED_FALLBACK"}
    )
    false_acceptances = sum(
        item.final_audit is not None and item.final_audit.status == "FAIL" for item in accepted
    )
    restricted = [
        min(item.duration_seconds, horizon_seconds) if item in verified else horizon_seconds
        for item in faulty
    ]
    return EvaluationMetrics(
        faulty_episodes=len(faulty),
        accepted_recoveries=len(accepted),
        verified_recoveries=len(verified),
        false_acceptances=false_acceptances,
        verified_recovery_rate=len(verified) / len(faulty) if faulty else None,
        false_acceptance_rate=false_acceptances / len(accepted) if accepted else None,
        restricted_recovery_time_seconds=mean(restricted) if restricted else None,
        configuration_restorations=sum(
            item.outcome.configuration_restored is True for item in faulty
        ),
        healthy_compensations=sum(item.outcome.status == "VERIFIED_FALLBACK" for item in faulty),
        inconclusive_verifications=sum(
            any(decision.status == "INCONCLUSIVE" for decision in item.verifications)
            for item in faulty
        ),
        total_cost_usd=sum(cost.cost_usd for item in records for cost in item.costs),
    )


def recall_at_k(rankings: Iterable[tuple[str, ...]], truth: Iterable[str], k: int) -> float | None:
    pairs = tuple(zip(rankings, truth, strict=True))
    return sum(actual in ranked[:k] for ranked, actual in pairs) / len(pairs) if pairs else None


def mean_reciprocal_rank(rankings: Iterable[tuple[str, ...]], truth: Iterable[str]) -> float | None:
    pairs = tuple(zip(rankings, truth, strict=True))
    if not pairs:
        return None
    scores = []
    for ranked, actual in pairs:
        try:
            scores.append(1 / (ranked.index(actual) + 1))
        except ValueError:
            scores.append(0.0)
    return mean(scores)
