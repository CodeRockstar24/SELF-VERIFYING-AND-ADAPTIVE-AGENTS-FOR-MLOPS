# VeriMLOps

Self-verifying and adaptive agents for MLOps. VeriMLOps serves NYC taxi trip-duration predictions on a local Kubernetes cluster. LLMs diagnose faults and propose repairs, a policy controller authorizes scoped actions, and an independent verifier checks service health and prediction quality after execution.

## Live Kubernetes benchmark

The team ran 15 matched episodes: three faults with each of four hosted LLMs and a deterministic four-model ensemble. For each fault, all five setups received identical anonymized evidence. Verification used two 60-second windows and a 120-second soak.

| Setup | Top-1 | Top-3 | MRR | Verified recovery | Median verified recovery | Mean LLM time | Estimated cost for three episodes |
|---|---:|---:|---:|---:|---:|---:|---:|
| GPT | 3/3 | 3/3 | 1.000 | 2/3 | 357.5 s | 5.79 s | $0.002539 |
| Gemini | 3/3 | 3/3 | 1.000 | 2/3 | 358.5 s | 1.96 s | $0.003149 |
| Claude | 3/3 | 3/3 | 1.000 | 2/3 | 360.1 s | 5.59 s | $0.011619 |
| Llama | 3/3 | 3/3 | 1.000 | 2/3 | 358.4 s | 7.05 s | $0.000766 |
| Four-model ensemble | 3/3 | 3/3 | 1.000 | 2/3 | 371.6 s | 17.60 s | $0.019095 |

- **Wrong model.** Restoring XGBoost produced 5/5 verified recoveries. Fault MAE increased from 517.0 to 609.2 seconds.
- **Slow inference.** Restoring the approved configuration produced 5/5 verified recoveries. Median fault-window p95 latency was 786.2 ms.
- **Dependency outage.** All five episodes escalated. Prediction requests failed while the feature service was unavailable, and that deployment was outside the executor’s repair scope.
- **Separate rollback challenge.** The first trial restored the checkpoint but failed sustained verification. The repeat achieved verified fallback with 806/806 successful requests.
- **Held-out audit.** The restored deployment passed on 402/402 December 2025 taxi trips with **537.0 s MAE** against a **571.0 s** limit and **34.2 ms p95** latency.

Each setup ran once per fault. The five setups tied on diagnosis and recovery counts in this sample. Recovery times include the verification windows, and costs are token-based estimates.

![Live Kubernetes experiment outcomes](results/live_outcomes.png)

## Results and evidence

| Result | Files |
|---|---|
| Final live matrix and methodology | [Summary](results/experiment_summary.md) · [All 15 runs](results/run_results.md) · [Benchmark CSV](results/llm_benchmark.csv) · [Raw episodes](results/member34/hosted_kubernetes/episode_results.jsonl) · [Run procedure](results/how_we_ran_it.md) |
| Audit, rollback, and validation | [Audit JSON](results/member34/hosted_kubernetes/final_audit.json) · [Rollback trial](results/member34/two_provider_study/rollback/rollback_result.json) · [Verified repeat](results/member34/two_provider_study/rollback_repeat/rollback_result.json) · [Recorded checks](results/member34/hosted_kubernetes/validation_checks.txt) · [Kubernetes logs and resources](results/member34/hosted_kubernetes/kubernetes_resources.txt) |
| Earlier pilots and model metrics | [Local pilot and mixed-mode diagnosis](results/member34/experiment_summary.md) · [Two-provider study](results/member34/two_provider_study/paper_evaluation.md) · [Four-provider ranked study](results/member34/four_provider_ranked/experiment_summary.md) · [Model metrics](results/member34/hosted_kubernetes/model_metrics.json) |
| ThinkFL historical localization | [237 labeled traces](ThinkFLGPU/final_results.csv) · [Original evaluation script](ThinkFLGPU/evaluate_run.py). The export contains 184 parsed predictions and 88 exact candidate matches. |
| Submission material | [Sample paper](results/VeriMLOps_Sample_Paper.docx) · [Complete published archive](VeriMLOps-Results-Archive-2026-12-07.zip) · [Results directory](results/) |

## Run the project

Create a Python 3.14 environment, activate it, then run these commands from the repository root:

```shell
python -m pip install -e ".[dev,member4,research]"
python -m pytest -q tests member4/tests
python scripts/validate_contracts.py
python scripts/run_member4_demo.py
```

The recorded demo runs offline. For Kubernetes and hosted-provider reproduction, follow the [local platform setup](results/member34/reproduction/README.md), the [live experiment guide](results/member34/hosted_kubernetes/reproduction.md), and the [provider setup](member4/README.md). The live-run verification code is included in this checkout.

## Repository map

| Location | Contents |
|---|---|
| [`src/verimlops`](src/verimlops/) | Contracts, policy controller, executor, verifier, rollback and evaluation |
| [`ThinkFLGPU`](ThinkFLGPU/) | Historical ThinkFL traces and localization results |
| [`ml_pipeline`](ml_pipeline/), [`services`](services/), [`infrastructure`](infrastructure/) | Dataset manifests, pretrained regressors, taxi services, Kubernetes and observability |
| [`member4`](member4/) | Four-provider live diagnosis, ensemble and proposal handoff |
| [`results/member34`](results/member34/) | Experiment records, supplemental benchmarks and reproduction scripts |
| [`research`](research/) | Methodology, limitations, prior work and interface specification |

[MIT License](LICENSE)

## How to explain the benchmark in a presentation

Each row is one agent setup tested on the same three faults. **Top-1** counts how often it put the correct component first. **Top-3** counts how often the correct component appeared anywhere in its first three choices. **MRR** averages the reciprocal rank of the correct component, so 1.000 means it ranked first every time.

**Why 3/3 diagnoses and 2/3 recoveries?** Every setup identified the affected component in all three cases. The executor was authorized to repair the inference deployment, so it restored the approved model after the wrong-model fault and restored the approved configuration after the slowdown. The independent verifier confirmed both repairs. In the third case, every setup identified the feature service outage. That deployment was outside the executor’s repair scope, so the system escalated without submitting a repair. The team reset the service afterward, and that reset was excluded from the recovery count. [Run-by-run results](results/run_results.md)

**Median verified recovery** is the middle time across the two successful repairs, measured from fault injection through the verifier’s checks. **Mean LLM time** is the average time spent getting a diagnosis across all three episodes. **Estimated cost** totals the model calls for those three episodes using token-based estimates. Gemini produced diagnoses fastest, Llama had the lowest estimated cost, and the ensemble took longer and cost more while matching the individual setups’ outcomes in this pilot.

### What to say out loud

> We tested five agent setups on the same three Kubernetes faults. Every setup identified the right component all three times. Two faults could be repaired within the executor’s permissions, and the independent verifier confirmed both repairs. The feature service outage was outside those permissions, so it was correctly diagnosed and escalated. That’s why each row shows three correct diagnoses and two verified recoveries. We ran each setup once per fault, so the results demonstrate how the system behaved in this pilot.
