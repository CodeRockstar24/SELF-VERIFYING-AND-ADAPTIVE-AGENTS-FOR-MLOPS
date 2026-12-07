# VeriMLOps team handoff

We ran **15 tests on the local Kubernetes taxi prediction service**, with live calls to GPT, Gemini, Claude, and Llama. Every setup ranked the correct component first on all three faults. The system recorded **10 verified recoveries and 5 escalations**.

## What Member4 delivered

- Connected the four LLMs through a shared interface and checked the format of their replies and the evidence they cited.
- Turned live incident observations into a ranked diagnosis and a repair proposal when an approved repair was available.
- Compared each model on its own with all four voting together. Each setup received the same anonymized evidence for a given fault.
- Connected the proposals to Justin’s safety controller and recorded what happened when Javon’s restricted executor applied the approved changes. Justin’s independent verifier checked whether the service recovered.

## What happened in the tests

| Fault | What we observed | Outcome across the five setups |
|---|---|---|
| Wrong model | Mean absolute prediction error rose from 517.0 to 609.2 seconds | **5 verified recoveries** after restoring XGBoost |
| Slow inference | The median of the measured p95 latencies was 786.2 ms while the fault was active | **5 verified recoveries** after restoring the approved configuration |
| Dependency outage | Every prediction request failed while the feature service was unavailable | **5 correct diagnoses and escalations**. The feature service was outside the executor’s approved repair scope |

- **Automatic rollback:** In a separate challenge, a candidate change failed verification. The repeat restored the approved checkpoint automatically, and all 806 fallback requests succeeded across the verification windows. The first trial restored the checkpoint and failed sustained verification after an inference container restart.
- **Held-out audit:** After the experiment, the restored service passed a separate test on **402 December 2025 taxi trips**. All 402 requests succeeded. Mean absolute prediction error was **537.0 seconds** against a **571.0-second** limit. The p95 request latency was **34.2 ms**.
- **Final checks:** 76 automated tests passed. Repository-wide Ruff and mypy checks passed. The local API was ready and serving XGBoost at handoff.

## What the team can report

All five setups produced the same diagnosis and recovery outcomes on these three faults. The experiment shows that diagnosis, approval, execution, and verification work together on a real local service. Each setup was tested once per fault. A larger study would be needed to determine whether one setup recovers incidents more reliably than another.

- [How we set up and ran the tests](how_we_ran_it.md)
- [Results for each of the 15 tests](run_results.md)
- [Source CSV for Table 1 in the sample paper](llm_benchmark.csv)
- [Outcome figure](live_outcomes.png)
