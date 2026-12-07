"""Exercise validated persistence, replay, and episode-level scoring together."""

from verimlops.contracts.examples import episode
from verimlops.evaluation.metrics import evaluate_episodes
from verimlops.evaluation.replay import load_episode_jsonl


def test_synthetic_episode_round_trip_and_evaluation(tmp_path) -> None:
    path = tmp_path / "episodes.jsonl"
    expected = episode()
    path.write_text(expected.model_dump_json() + "\n", encoding="utf-8")

    loaded = load_episode_jsonl(path)
    metrics = evaluate_episodes(loaded, horizon_seconds=600)

    assert loaded == (expected,)
    assert metrics.faulty_episodes == 1
    assert metrics.verified_recoveries == 1
    assert metrics.false_acceptance_rate == 0.0
