# Live Kubernetes evaluation with four hosted LLMs

We ran three controlled faults using GPT, Gemini, Claude, Llama, and a deterministic four-model vote. Each episode started from the approved XGBoost deployment. The fault was injected into the local Kubernetes service and measured with 202 requests. Hosted models received only categorical observations with pseudonymous component names. The episode records contain usage for 24 hosted model diagnoses. Each ensemble episode called four models before aggregation.

The controller authorized an allowlisted proposal when the observed state supported a repair and the highest-ranked component was the inference deployment. Independent verification required two 60-second windows and a 120-second soak. It measured prediction error, latency, errors, and throughput, and bound responses to the expected deployment identity. Resets after the recorded outcome do not count as recovery.

The frozen baseline was calibrated on 400 separate September trips. Recovery verification used an October pool of 402 trips. The local seed was held fixed at 101. The frozen gates capped p95 latency at 500 ms, request errors at 1%, absolute prediction MAE at 571 seconds, and relative MAE degradation at 10%. Verified throughput needed to reach 95% of the clean baseline.

## Results

| Test setup | Top-1 | Top-3 | MRR | Approved | Verified | Median verified recovery time | Mean live LLM time | Reference cost (USD) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GPT | 3/3 | 3/3 | 1.000 | 2/3 | 2/3 | 357.5 s | 5.79 s | 0.002539 |
| Gemini | 3/3 | 3/3 | 1.000 | 2/3 | 2/3 | 358.5 s | 1.96 s | 0.003149 |
| Claude | 3/3 | 3/3 | 1.000 | 2/3 | 2/3 | 360.1 s | 5.59 s | 0.011619 |
| Llama | 3/3 | 3/3 | 1.000 | 2/3 | 2/3 | 358.4 s | 7.05 s | 0.000766 |
| All four | 3/3 | 3/3 | 1.000 | 2/3 | 2/3 | 371.6 s | 17.60 s | 0.019095 |

| Fault | GPT | Gemini | Claude | Llama | All four | Identical hosted evidence |
|---|---|---|---|---|---|---|
| Wrong model | Verified recovery | Verified recovery | Verified recovery | Verified recovery | Verified recovery | Yes |
| Inference latency | Verified recovery | Verified recovery | Verified recovery | Verified recovery | Verified recovery | Yes |
| Dependency outage | Escalated | Escalated | Escalated | Escalated | Escalated | Yes |

| Measured fault | Median MAE (s) | Median p95 (ms) | Median request error rate |
|---|---:|---:|---:|
| Wrong model | 609.2 | 34.2 | 0.0% |
| Inference latency | 517.0 | 786.2 | 0.0% |
| Dependency outage | — | 3030.3 | 100.0% |

The run recorded 5 escalations, 10 verified recoveries.

Recovery rates include all three faults. A dependency outage may correctly escalate because the restricted executor repairs only inference. A provider failure or unverified execution does not count as recovery. Reference costs are estimated from tokens at the study rates. The sample has one episode per fault and setup. It supports descriptive comparisons and an integration demonstration. A larger study is needed to establish whether one model reliably recovers more incidents than another.

## Held-out deployment audit

The final approved deployment scored PASS on 402 separate December 2025 TLC trips. 402 requests succeeded. MAE was 537.0 seconds and p95 latency was 34.2 ms. This is one audit of the restored deployment. These trips were kept outside provider diagnosis and recovery verification. [NYC TLC trip data](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page)

[Audit record](final_audit.json)

## Evidence and reproduction

- [Run-level benchmark CSV](llm_benchmark.csv)
- [Validated episode records](episode_results.jsonl)
- [Outcome figure](live_outcomes.png)
- [Reproduction instructions](reproduction.md)
- [Separate automatic rollback challenge](../two_provider_study/paper_evaluation.md)
- [Preserved startup attempt](startup_attempt.json)
- [Good and bad model measurements](model_metrics.json)
- [Final platform smoke test](platform_smoke_test.txt)
- [Kubernetes resources and logs](kubernetes_resources.txt)
- [Test, lint, and type-check results](validation_checks.txt)
