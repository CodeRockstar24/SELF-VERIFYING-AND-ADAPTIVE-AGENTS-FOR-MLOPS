# VeriMLOps - Member 1

Independent verification, safe recovery control, and reproducible evaluation for
LLM-guided MLOps remediation.

**Current status: all five local Member 1 steps are implemented.** This includes
contracts, an independent verifier, deterministic policy controller, durable
journal, checkpoint-bound compensation, replayable evaluation, tests, and research
methodology. No live Kubernetes recovery experiment has been run.

## Open in VS Code

Open this folder: `C:\Users\elroy\OneDrive\Desktop\agentP2`.
The workspace settings select `.venv/Scripts/python.exe`. If VS Code still shows
Python 3.12, run **Python: Select Interpreter** and choose this project's `.venv`.
The existing Python extension can be used; no new editor extensions are required.

In the VS Code PowerShell terminal, run these from the project root:

```powershell
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe -m verimlops doctor
.\.venv\Scripts\python.exe scripts/storage_report.py
.\.venv\Scripts\python.exe scripts/run_contract_demo.py
.\.venv\Scripts\python.exe scripts/run_member4_demo.py
.\.venv\Scripts\python.exe scripts/run_fixture_episode.py --output artifacts\fixture\episodes.jsonl
.\.venv\Scripts\python.exe scripts/evaluate_episodes.py artifacts\fixture\episodes.jsonl --horizon-seconds 600
powershell -NoProfile -File scripts/check.ps1
```

You do not need to activate the environment or change PowerShell execution policy.
VS Code also provides **Terminal > Run Task > Member 1: Check setup**.

## What is installed

- Python 3.14 (64-bit), installed per user, and one isolated project environment.
- Pydantic for validated records and JSON Schema; HTTPX for future HTTP adapters;
  PyYAML for scenario and policy files.
- NumPy and SciPy for regression metrics and statistical analysis.
- Matplotlib for later figures, and pypdf for extracting research source text.
- pytest, pytest-cov, Ruff, mypy, and SciPy/YAML type stubs for development checks.
- SQLite, JSON, logging, and other standard-library tools come with Python.

The exact installed dependency versions are recorded in `requirements.lock.txt`.
`pyproject.toml` is the source of dependency ranges and tool configuration.
No Docker, Kubernetes, WSL, taxi dataset, training frameworks, or local LLM weights
are part of this setup. Git and the VS Code Python extension were already present.

## Project layout

```text
agentP2/
|-- .vscode/                  Interpreter, local tasks, and debug configuration
|-- src/verimlops/
|   |-- contracts/           Versioned schemas and synthetic examples
|   |-- verification/        Health, state, throughput, and regression-quality gates
|   |-- controller/          Policy, recovery state machine, leases, and action journal
|   |-- recovery/            Checkpoint-bound compensation planning
|   |-- adapters/            Typed interfaces and synthetic test doubles
|   |-- evaluation/          Step 5: experiment orchestration and metrics
|   |-- agents/              Multi-provider diagnosis and safe action proposals
|   |-- diagnostics.py       Local environment checks only
|   `-- __main__.py          Local setup diagnostic command
|-- tests/                   Unit, contract, and integration test locations
|-- configs/                 Versioned action, policy, and verification settings
|-- schemas/                 Generated versioned JSON Schemas
|-- experiments/scenarios/   Proposed matched experiment matrix
|-- examples/                Explicitly synthetic wire examples
|-- research/                Methodology, literature, evaluation, and diagrams
|-- scripts/                 Validation, fixture replay, evaluation, and storage tools
|-- data/                    Small local fixtures only
|-- artifacts/               Ignored generated reports and local output
|-- pyproject.toml           Package metadata and development configuration
`-- requirements.lock.txt    Exact dependency versions for this environment
```

The full local Member 1 stack is implemented. `research/roadmap.md` distinguishes
that completed software work from pending team-testbed calibration and experiments.

## Recreate this environment

Python 3.14 must already be installed. From the project root:

```powershell
powershell -NoProfile -File scripts/bootstrap.ps1
```

This creates `.venv` if absent, installs the locked packages without a pip download
cache, installs this project in editable mode, and checks the environment. The
lock captures a Windows x64 / Python 3.14 setup; other platforms must resolve and
validate compatible wheels separately. The old broken environment is preserved
as `.venv.broken-20261201`; nothing in it is used by the new environment.

For deliberate dependency updates, edit `pyproject.toml`, resolve packages in the
project environment, rerun checks, and regenerate the lock with `pip freeze
--all --exclude verimlops-member1`. Preserve the platform/version header.

## Storage budget

The maximum local project budget is **5 GB**, leaving headroom under the requested
5-6 GB ceiling. Dependency installs use `--no-cache-dir` and binary wheels to avoid
large source builds. `scripts/storage_report.py` reports logical file sizes for
this workspace (including its environment and preserved backup) and the Python
installation. Extra known installer/cache directories can be included with
`--extra-path`. Nested paths are counted once. Shared Windows installer caches and
unrelated VS Code extensions are not counted unless explicitly supplied. Logical
sizes are not an exact measurement of physical disk allocation or OneDrive copies.
A report exits unsuccessfully when its measured total exceeds the configured cap.

Generated reports are kept under `artifacts/setup/`. Retain small result records;
do not add the full taxi dataset, model checkpoints, or bulk telemetry here. There
is no background cleanup or automatic file deletion.

## Research and integration boundaries

Member 1 owns the independent policy controller, verifier, recovery/compensation
logic, evaluator, and methodology. Member 2 owns historical ThinkFL localization;
Member 3 owns the ML platform, dataset, telemetry, fault injector, and actual
namespace-restricted executor; Member 4 owns LLM diagnosis/proposal integrations.

CPU-only development is sufficient for Member 1. Later local tests will use
explicitly labeled simulated adapters. Real Kubernetes recovery and rollback
validation must run on the team's isolated testbed before those outcomes can be
claimed. Diagnosis, action authorization, and final audit remain separate roles.
The diagram's Docker executor is an architectural abstraction to refine into the
namespace-restricted Kubernetes boundary described in the project brief.

The attached master prompt is a requirements reference. All five local workflow
steps are complete; real testbed integration and execution remain team work.
