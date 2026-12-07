# VeriMLOps two-provider pilot

## Research questions

1. How well do GPT and Claude rank the component responsible for an incident when both receive the same evidence? Does deterministic rank voting improve the result?
2. Can an independent controller and verifier distinguish a configuration change from a successful recovery on the local taxi service?

## Hosted diagnosis

We wrote nine fictional incidents covering prediction errors, high latency, and request failures. Cases varied which component caused the symptom across the API, feature producer, and inference worker. Each pair received the same serialized incident and the same evidence budget. Ground-truth component labels were applied offline. They were excluded from prompts, along with Kubernetes credentials, raw cluster telemetry, witness labels, and audit data.

The hosted calls used `gpt-4.1-mini-2025-04-14` and `claude-haiku-4-5-20251001`. The ensemble reused the two validated replies and summed reciprocal ranks. Ties used the existing stable entity-key ordering. The primary benchmark reports 18 logical hosted diagnoses and 9 deterministic replays. Schema validation can trigger one additional provider request. No Gemini, Llama, or mock replies contributed to this comparison. A separate smoke test passed for both standard project adapters.

| Arm | Valid diagnoses | Top-1 | Top-3 | MRR | Mean latency | Estimated cost for nine cases |
|---|---:|---:|---:|---:|---:|---:|
| GPT | 9/9 | 6/9 | 9/9 | 0.815 | 4.68 s | $0.00821 |
| Claude | 9/9 | 7/9 | 9/9 | 0.889 | 6.07 s | $0.03855 |
| GPT + Claude | 9/9 | 7/9 | 9/9 | 0.889 | 6.20 s | $0.04676 |

The ensemble tied Claude on aggregate ranking accuracy and changed which cases were correct. Its latency estimate assumes parallel member calls and adds measured voting time. Its cost is the sum of the two member estimates. The replay incurred no extra API charge. Rates use the same uncached-token estimates as the [original pilot](../experiment_summary.md).

For two fixtures with reviewed repair recipes, every arm produced a valid proposal that the controller approved in an offline replay. The other 21 arm-case pairs had no approved fixture recipe and made no submission. This checks the proposal and controller handoff without executing a fixture on Kubernetes.

### Sensitivity and operational-summary replay

We repeated the same nine fictional cases with a neutral monitored deployment name in the incident envelope. GPT and Claude had the same top-1 totals as in the main run. The ensemble tied Claude in both runs.

| Arm | Neutral-resource top-1 | Neutral-resource top-3 | Neutral-resource MRR | Operational-summary top-1 |
|---|---:|---:|---:|---:|
| GPT | 6/9 | 9/9 | 0.815 | 3/3 |
| Claude | 7/9 | 8/9 | 0.843 | 3/3 |
| GPT + Claude | 7/9 | 9/9 | 0.870 | 3/3 |

The operational-summary comparison used three fixed, pseudonymous summaries derived from the measured wrong-model, latency, and dependency-outage cases. The prompts contain categorical observations and fictional component names. Logs, raw telemetry, actual identifiers, digests, and witness rows remained local. Each arm found the correct component in all three cases. The summaries contain strong localization clues and constitute a small replay of existing incidents. They do not measure the recovery effect of changing which hosted model controls a new deployment episode.

## Local Kubernetes evidence

The [earlier operational pilot](../experiment_summary.md) demonstrated independently verified recovery from wrong-model routing and excess latency, and escalation for an outage outside the restricted executor scope. It used local Llama as its diagnosis source. Those runs supply platform evidence and are excluded from the GPT and Claude comparison.

The rollback trial is a separate deterministic challenge. It starts with the frozen approved checkpoint and temporarily authorizes a bounded latency-inducing candidate inside the trial process. A formal verification failure triggers a separately authorized rollback to the exact approved pre-action identity. The same calibrated verifier evaluates fallback with two 60-second windows and a 120-second soak.

The first trial rejected the candidate after p95 latency reached 767.9 ms. The controller approved compensation and the executor restored the checkpoint. The inference container exited with code 139 during the first fallback window and restarted. That window had 184 of 202 successful requests. The next window and soak passed at p95 of 17.8 ms and 17.7 ms respectively. The sustained fallback still failed, so the outcome was `RESTORED_CONFIGURATION`. No manual cleanup was needed.

The repeat used the same workload and thresholds. The verifier rejected the candidate at roughly 768 ms p95, and the controller again authorized restoration of the checkpoint. This time all 806 fallback requests succeeded and p95 measured 18.0 ms, 18.7 ms, and 17.9 ms across the two windows and soak. The final outcome was `VERIFIED_FALLBACK` in 509.3 seconds from the start of the trial, including both verification phases. The API reported ready with the XGBoost model after the run. No manual cleanup was needed.

| Rollback trial | Checkpoint restored | Sustained fallback | End-to-end time |
|---|---|---|---:|
| First | Yes | FAIL | 510.5 s |
| Repeat | Yes | PASS | 509.3 s |

## Interpretation

The nine fixtures are a small, hand-authored sample and the diagnoses score component localization. The main fixture envelope names the inference deployment as the monitored resource in every case. The deployments responsible for the symptoms are balanced across the three components. The data support a paired fixture comparison and a local demonstration of guarded execution. A claim that GPT, Claude, or their ensemble improves deployed recovery requires a new paired Kubernetes study with evidence approved for both hosted providers, matched resets, repeated runs, and held-out audit episodes. There is no statistical superiority claim.

## Reproduce and inspect

Run the tools from the repository root with the project package installed and a prepared local cluster. The default branch includes the rollback launcher and the verification patch. [Platform preparation guide](../reproduction/README.md)

```powershell
$env:PYTHONPATH = (Get-Location).Path
python results/member34/reproduction/run_two_provider_study.py --env <local-env-file> --output <new-study-directory>
python results/member34/reproduction/replay_two_provider_policy.py <new-study-directory>
python results/member34/reproduction/run_two_provider_study.py --env <local-env-file> --output <new-sensitivity-directory> --neutral-resource
python results/member34/reproduction/run_operational_summary_benchmark.py --env <local-env-file> --output <new-summary-replay-directory>
python results/member34/reproduction/run_local_rollback_trial.py --output <new-trial-directory>
```

- [Matched diagnosis CSV](diagnosis_benchmark.csv)
- [Validated diagnoses and API usage](diagnoses.jsonl)
- [Policy replay CSV](policy_replay.csv)
- [Neutral-resource sensitivity CSV](neutral_resource/diagnosis_benchmark.csv)
- [Operational-summary replay CSV](operational_summaries/diagnosis_benchmark.csv)
- [Standard provider adapter smoke test](production_adapter_smoke.json)
- [First local rollback trial](rollback/rollback_result.json)
- [Verified repeat of the local rollback trial](rollback_repeat/rollback_result.json)
- [Diagnosis artifact integrity checks](artifact_integrity.json)
- [Test and static-check exit codes](validation_checks.json)
