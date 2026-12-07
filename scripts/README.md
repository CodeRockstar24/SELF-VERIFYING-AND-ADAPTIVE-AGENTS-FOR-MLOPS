# Local development scripts

Run scripts from the project root. `bootstrap.ps1` recreates the pinned Python
setup; `check.ps1` checks imports, native libraries, dependency consistency, code
style, types, contracts, tests, and logical storage. Neither invokes live infrastructure.

`storage_report.py` defaults to a 5 GB cap. Add `--json` for a machine-readable
report or repeated `--extra-path DIRECTORY` flags for known setup/cache folders.
It does not delete anything or monitor future disk growth in the background.

`export_contracts.py` regenerates schemas and synthetic examples from the Python
models. `validate_contracts.py` detects stale exports and validates every example.
`run_contract_demo.py` exercises a local dry-run handoff without live infrastructure.
`run_fixture_episode.py` writes a validated synthetic JSONL episode, and
`evaluate_episodes.py` replays validated episode files and prints exact metrics.
`run_member4_demo.py` runs four explicitly recorded provider responses through the
strict multi-LLM aggregation and proposal boundary without making paid API calls.
