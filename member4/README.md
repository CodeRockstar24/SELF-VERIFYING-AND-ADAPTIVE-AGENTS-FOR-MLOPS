# Member 4 agent handoff

GPT, Gemini, Claude, and hosted Llama implement the same provider interface. A single agent returns a validated `RankedDiagnosis` and a provider response with timing and token usage. The ensemble sums reciprocal ranks and breaks ties by entity key.

The proposal builder turns a diagnosis and a typed repair from trusted configuration into an `ActionProposal`. The Member 1 controller owns authorization, execution preconditions, and recovery decisions. The hosted benchmark used categorical observations with pseudonymous component names. [Benchmark procedure](../results/how_we_ran_it.md)

## Offline checks

From the repository root in an activated Python 3.14 environment, run:

```shell
python -m pip install -e ".[dev,member4]"
python -m pytest -q member4/tests
python -m member4.demo
```

## Live provider setup

Use an ignored `member4/.env` or supply values in the process environment. Start with the [credential template](../.env.example). The hosted benchmark uses `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, and `LLAMA_API_KEY`. Use the corresponding `_MODEL` settings to pin model IDs and record the exact IDs in each run.

`python test_live_llms.py` calls the four providers with a synthetic incident. Run it when you are ready to use your API accounts. The [live matrix guide](../results/member34/hosted_kubernetes/reproduction.md) covers the Kubernetes workload and restricted executor.
