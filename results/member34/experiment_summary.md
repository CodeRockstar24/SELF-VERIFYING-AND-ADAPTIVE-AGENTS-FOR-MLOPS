# VeriMLOps local experiment results

## Local Kubernetes recovery pilot

The pilot calibrates with 400 unique September trips and probes against 402 unique October witness trips from [NYC TLC](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page). Training and audit partition descriptions come from Javon’s manifest. The pilot did not use audit rows.

The calibration-only MAE ceiling was 571 seconds. The relative degradation limit was 10%. Verification bound successful responses to the unchanged observed inference pod and required two 60-second windows and a 120-second soak.

| Fault | Measured fault | Controller | Verification | Time to result |
|---|---|---|---|---:|
| WRONG_MODEL | MAE 517.0 → 609.2 s | APPROVED | PASS | 330.5 s |
| INFERENCE_LATENCY | p95 16.9 → 767.6 ms | APPROVED | PASS | 333.0 s |
| DEPENDENCY_OUTAGE | 100% request failures | NOT_SUBMITTED | NOT_RUN_WITHOUT_APPROVED_REPAIR | 91.6 s |

Each Kubernetes episode uses the live, local Llama adapter. Cleanup is excluded from recovery. The restricted executor can repair the inference deployment. An outage in the feature deployment requires an authorized escalation path.

## Matched diagnosis benchmark

All 15 rows use fictional evidence. GPT and Claude use live hosted calls, Llama runs live locally, and Gemini uses a hand-authored mock. The ensemble reuses those replies. This benchmark measures entity localization and proposal handoff on fixtures. The Kubernetes pilot above provides the live recovery measurements.

| Arm | Inputs | Recall@1 | Recall@3 | MRR |
|---|---|---:|---:|---:|
| B1 openai | LIVE | 1.000 | 1.000 | 1.000 |
| B2 gemini | SYNTHETIC | 0.667 | 0.667 | 0.667 |
| B3 claude | LIVE | 1.000 | 1.000 | 1.000 |
| B4 llama | LIVE | 0.667 | 1.000 | 0.778 |
| A3 ensemble | RECORDED+SYNTHETIC | 0.667 | 1.000 | 0.833 |

Hosted capability checks passed for OpenAI, Claude. Uncached-token estimates use the published [OpenAI model rates](https://developers.openai.com/api/docs/models/gpt-4.1-mini) and [Claude rates](https://platform.claude.com/docs/en/about-claude/pricing). The ensemble cost column sums its source calls and does not represent an additional charge.

## Scope

This is a one-seed pilot. The dataset, thresholds, and diagnostics were developed on team fault scenarios. Keep the synthetic diagnosis benchmark and Kubernetes recovery results separate when writing the paper. Additional matched deployment runs, calibrated replication, and independent audit are required for general comparative recovery claims.

## Reproduction checks

- Unit and integration tests. Exit code: 0. [pytest_check.txt](pytest_check.txt)
- Repository-wide Ruff. Exit code: 1. [ruff_check.txt](ruff_check.txt)
- Repository-wide mypy. Exit code: 1. [mypy_check.txt](mypy_check.txt)

## Preserved retry

The first live latency attempt ended `UNRESOLVED` after an HTTP error during post-repair observation. Its policy and execution records remain in `episode_results.jsonl`. The latency row above reports the separate retry.
