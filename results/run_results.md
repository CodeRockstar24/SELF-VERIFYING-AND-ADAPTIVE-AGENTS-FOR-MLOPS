# Results for all 15 live tests

Every setup ranked the correct component first in all three faults. The time shown runs from fault injection through verified recovery and includes the verification windows.

| Fault | Models used | Proposed repair | Controller | Outcome | Time to verified recovery |
|---|---|---|---|---|---:|
| Wrong model | GPT | Restore XGBoost | Approved | Verified recovery | 356.8 s |
| Wrong model | Gemini | Restore XGBoost | Approved | Verified recovery | 355.8 s |
| Wrong model | Claude | Restore XGBoost | Approved | Verified recovery | 360.1 s |
| Wrong model | Llama | Restore XGBoost | Approved | Verified recovery | 361.1 s |
| Wrong model | All four | Restore XGBoost | Approved | Verified recovery | 362.2 s |
| Slow inference | GPT | Restore configuration | Approved | Verified recovery | 358.2 s |
| Slow inference | Gemini | Restore configuration | Approved | Verified recovery | 361.2 s |
| Slow inference | Claude | Restore configuration | Approved | Verified recovery | 360.1 s |
| Slow inference | Llama | Restore configuration | Approved | Verified recovery | 355.8 s |
| Slow inference | All four | Restore configuration | Approved | Verified recovery | 381.0 s |
| Dependency outage | GPT | — | No proposal submitted | Escalated | — |
| Dependency outage | Gemini | — | No proposal submitted | Escalated | — |
| Dependency outage | Claude | — | No proposal submitted | Escalated | — |
| Dependency outage | Llama | — | No proposal submitted | Escalated | — |
| Dependency outage | All four | — | No proposal submitted | Escalated | — |

The dependency outages escalated because the feature deployment was outside the restricted executor’s repair scope.
The team reset the service afterward for the next trial. Those resets were excluded from the recovery results.

## Source data for Table 1 in the sample paper

The [original benchmark CSV](llm_benchmark.csv) contains one row per live Kubernetes test. It is copied from the experiment recorded on the integration branch at commit `39511c4`. In the CSV, `B1` is GPT, `B2` is Gemini, `B3` is Claude, `B4` is Llama, and `A3` is the four-model vote.

- **Top-1 diagnosis** counts the rows where `recall_at_1` is `1`, out of the three faults for that setup.
- **Verified recoveries** counts the rows with `status` equal to `VERIFIED_RECOVERY`, out of the same three faults.
- **Median recovery time** uses the two verified `recovery_time_seconds` values for each setup. For example, GPT’s 356.8 s and 358.2 s give a median of 357.5 s.
- **Mean LLM time** averages `latency_ms` across all three faults for each setup, then divides by 1,000 to report seconds.

[Back to the experiment summary](experiment_summary.md)
