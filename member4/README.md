# Member 4 diagnosis and proposal handoff

This handoff supports GPT and Claude. The offline demo uses simulated providers and emits a version 1 `ActionProposal` for Member 1.

## Test with Member 1's contracts

Use the project Python environment from Member 1's branch, or install its dependencies in the environment you use for this repo. Member 1's branch specifies Python 3.14. If its `verimlops` package is already installed in your environment, run the tests directly. Otherwise, point `PYTHONPATH` at its `src` folder. For example, from the Member 4 repository root in PowerShell:

```powershell
git worktree add --detach ..\verimlops-member1 origin/feature/member1-verification
$env:PYTHONPATH = (Resolve-Path '..\verimlops-member1\src').Path
python -m pytest -q member4/tests
python -m member4.demo | Set-Content -Encoding utf8NoBOM member4-proposal.json
```

Use an existing Member 1 checkout if you have one. The handoff tests are skipped when `verimlops` is unavailable. The demo emits a synthetic fixture for a controller or policy test. Run it with Member 1's synthetic checkpoint and test policy.

## Use the handoff in Python

`SingleAgent(OpenAIAdapter(), "gpt").run(incident)` or `SingleAgent(ClaudeAdapter(), "claude").run(incident)` returns a validated `RankedDiagnosis` and an `LLMResponse` with provider usage and latency. Supply the public `IncidentBundle` and, if available, pass producer-reviewed UTF-8 log, metric, trace, or state bytes in `diagnostic_artifacts`, keyed by evidence ID. The code checks the content digests before sending the artifacts. The telemetry producer is responsible for removing credentials and hidden labels from those artifacts.

`compare(incident, (gpt, claude))` gives both agents the same incident and returns one ranked diagnosis plus the individual results. Each model contributes `1 / rank` per entity. The entity key breaks ties. For independent experiments, use the appropriate episode context for each run.

`build_proposal(incident, diagnosis, action)` returns an `ActionProposal`. Supply a typed action from your trusted test or integration configuration, including any known-good target identity. The builder checks that the top diagnosis targets the incident deployment and that the proposed action matches its observed state. Member 1 passes the proposal to its controller, which owns policy approval, authorization expiration, execution, and recovery reporting. Keep the issued proposal for delivery retries so the same payload and idempotency key are reused.

## Provider checks

Install the provider SDKs and test dependencies with `python -m pip install openai anthropic python-dotenv pytest`.

Run the provider-only checks with `python -m pytest -q member4/tests/test_providers.py`. They use mocked provider clients.

For the live smoke test, put your credentials in an ignored `member4/.env` file.

```dotenv
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
```

Run `python check_api_keys.py` from the repository root to check both keys in that file. The script only requests the available model list and prints a result for each provider.

Run `python test_live_llms.py` from the repository root. It sends a synthetic incident to GPT and Claude using your API accounts and exits with status 1 if either check fails. You can set `OPENAI_MODEL` and `ANTHROPIC_MODEL` in `member4/.env` to select models. To report estimated costs, set each provider's `_INPUT_PER_M` and `_OUTPUT_PER_M` variables in USD per million tokens, using the `OPENAI` or `ANTHROPIC` prefix.
