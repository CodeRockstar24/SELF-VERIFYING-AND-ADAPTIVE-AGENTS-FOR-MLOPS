import json

import pytest

from verimlops.contracts.examples import episode
from verimlops.evaluation.metrics import (
    evaluate_episodes,
    mean_reciprocal_rank,
    recall_at_k,
)
from verimlops.evaluation.replay import load_episode_jsonl
from verimlops.evaluation.statistics import matched_bootstrap_interval, paired_differences


def test_recovery_metrics_use_explicit_denominators() -> None:
    metrics = evaluate_episodes((episode(),), horizon_seconds=600)
    assert metrics.faulty_episodes == 1
    assert metrics.verified_recovery_rate == 1.0
    assert metrics.false_acceptance_rate == 0.0
    assert metrics.restricted_recovery_time_seconds == 120.0


def test_false_acceptance_is_undefined_with_no_acceptance() -> None:
    unresolved_outcome = episode().outcome.model_copy(
        update={"status": "UNRESOLVED", "service_verified": False}
    )
    unresolved = episode().model_copy(update={"outcome": unresolved_outcome})
    metrics = evaluate_episodes((unresolved,), horizon_seconds=600)
    assert metrics.false_acceptance_rate is None
    assert metrics.restricted_recovery_time_seconds == 600


def test_localization_metrics() -> None:
    rankings = (("service-a", "service-b"), ("service-c", "service-a"))
    truth = ("service-a", "service-a")
    assert recall_at_k(rankings, truth, 1) == 0.5
    assert mean_reciprocal_rank(rankings, truth) == 0.75


def test_matched_bootstrap_is_reproducible() -> None:
    differences = paired_differences((1.0, 2.0, 3.0), (0.0, 1.0, 1.0))
    first = matched_bootstrap_interval(differences, samples=500, seed=17)
    second = matched_bootstrap_interval(differences, samples=500, seed=17)
    assert first == second


def test_replay_rejects_duplicate_scenario_arm(tmp_path) -> None:
    path = tmp_path / "episodes.jsonl"
    line = episode().model_dump_json()
    path.write_text(line + "\n" + line + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        load_episode_jsonl(path)


def test_replay_rejects_corrupt_record(tmp_path) -> None:
    path = tmp_path / "episodes.jsonl"
    path.write_text(json.dumps({"bad": "record"}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="line 1"):
        load_episode_jsonl(path)
