# How we ran the tests

## Team responsibilities

- **Javon’s platform** served taxi predictions on local Kubernetes, exposed service measurements, and provided the restricted executor and fault scripts.
- **Thang & Isaiah’s code** sent the same permitted observations to the models, checked their ranked answers, and built repair proposals for the appropriate deployment.
- **Justin’s controller and verifier** checked whether each proposed change was allowed and independently measured whether the service recovered after execution.

## The procedure for each test

1. Confirm that the taxi API is healthy and serving the approved XGBoost model in the local k3d cluster.
2. Inject one fault. Route to the intentionally bad model, add inference delay, or take the feature service offline.
3. Send 202 prediction requests during the fault and collect the observed behavior. Send only anonymized categories to the hosted models, such as whether the model changed or latency crossed the threshold. The exact metrics, raw logs, and credentials stayed local.
4. Run GPT, Gemini, Claude, Llama, or all four together. In the combined setup, each model makes an independent live call, and a fixed rule combines their rankings. The records contain usage for 24 live model diagnoses across the 15 tests.
5. Build a repair proposal when the measured state supports an approved action for the diagnosed component. Justin’s controller checks it against policy. Javon’s executor applies an approved repair to the inference deployment.
6. Independently test any applied repair over two 60-second windows and a 120-second soak. Confirm the expected deployment identity and check prediction error, request errors, latency, and throughput.
7. Save the outcome and return the deployment to its clean state before the next test. The reset is recorded separately from the recovery outcome.

## How we kept the comparison fair

- The evidence was identical across the five setups for each fault. We froze the quality limits before the experiment using 400 September taxi trips and used a separate October pool of 402 trips to verify recovery.
- The recovery checks used the same limits for every setup. These were p95 request latency at or below 500 ms, request errors at or below 1%, throughput at or above 95% of the clean baseline, and prediction-error limits of 571 seconds absolute and 10% relative degradation.
- After all 15 runs, we used a separate December sample for the final audit. Those trips were kept outside diagnosis and recovery verification. [NYC TLC trip data](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page)

## Reproduce the run

The launcher, verifier, detailed logs, and machine-readable records are available on [the default branch](../README.md). Reproducing the experiment requires the pretrained local taxi platform, a frozen verification configuration, restricted local Kubernetes credentials, and four API keys in an ignored local `.env` file. Follow the [platform setup](member34/reproduction/README.md) and the [live benchmark guide](member34/hosted_kubernetes/reproduction.md) first.

From the integration checkout in PowerShell, with the taxi API forwarded locally on port 18000, run the following commands with your own new run ID and output path.

```powershell
$env:PYTHONPATH = (Get-Location).Path
python results/member34/reproduction/run_live_episode_matrix.py --env member4/.env --run-id <new-run-id> --output <results-directory>
python results/member34/reproduction/audit_final_deployment.py --episode-results <results-directory>/episode_results.jsonl --output <results-directory>/final_audit.json
```

An initial startup attempt encountered a temporary HTTP 503 before a model call. The completed results come from the restarted set of tests. [Startup attempt record](member34/hosted_kubernetes/startup_attempt.json)

[Back to the experiment summary](experiment_summary.md)
