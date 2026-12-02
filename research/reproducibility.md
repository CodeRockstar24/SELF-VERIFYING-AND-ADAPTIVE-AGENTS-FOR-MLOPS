# Reproducibility guide

## Local Member 1 validation

From the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe scripts\export_contracts.py
.\.venv\Scripts\python.exe scripts\validate_contracts.py
.\.venv\Scripts\python.exe scripts\run_fixture_episode.py --output artifacts\fixture\episodes.jsonl
.\.venv\Scripts\python.exe scripts\evaluate_episodes.py artifacts\fixture\episodes.jsonl --horizon-seconds 600
powershell -NoProfile -File scripts\check.ps1
```

The fixture is synthetic and verifies the replay/evaluation path only. Exact
dependencies are in `requirements.lock.txt`; policy and verification settings are
versioned YAML. Generated schemas are checked into `schemas/`, and all wire
examples carry their synthetic status.

## Live experiment record

For every testbed run, archive the code revision, lock file, cluster and image
identities, model/feature/config digests, dataset manifest, scenario manifest,
policy versions, calibration record, workload seed, fault record, JSONL episode,
raw external evidence, final audit, and environment/storage report. Redact secrets
without changing decision fields. Record deviations before analysis.

