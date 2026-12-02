"""Load complete episode records without dropping failures or missing outcomes."""

from pathlib import Path

from verimlops.contracts.experiments import EpisodeResult


def load_episode_jsonl(path: str | Path) -> tuple[EpisodeResult, ...]:
    records: list[EpisodeResult] = []
    seen: set[tuple[str, str]] = set()
    for line_number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = EpisodeResult.model_validate_json(line)
        except ValueError as exc:
            raise ValueError(f"Invalid episode at line {line_number}: {exc}") from exc
        key = (item.context.scenario_id, item.context.experiment_arm)
        if key in seen:
            raise ValueError(f"Duplicate scenario/arm episode at line {line_number}: {key}")
        seen.add(key)
        records.append(item)
    if not records:
        raise ValueError("Episode file is empty")
    return tuple(records)
