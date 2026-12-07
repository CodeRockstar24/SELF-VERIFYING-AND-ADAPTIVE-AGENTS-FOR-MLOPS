# Four-provider VeriMLOps results

We compared GPT-4.1 mini, Gemini 3.5 Flash-Lite, Claude Haiku 4.5, and Meta Llama
3.3 70B Instruct through OpenRouter. The comparison used nine hand-authored
fictional incidents and three fixed, pseudonymous categorical summaries of
previous Kubernetes incidents. Every case used the same incident and evidence
digest for all four providers. The ensemble reused their answers and summed
reciprocal ranks, using a stable entity-key tie break.

All 48 individual hosted diagnoses and all 12 ensemble diagnoses validated.
The first ranked attempt used plain JSON mode for Gemini and Llama. Gemini
replies and some Llama replies then failed the diagnosis schema. This run
enabled provider-native schema constraints for both adapters and kept the
same local validation. The first attempt is preserved as an adapter check.
Its incomplete ensemble rows are excluded from the final comparison. [First fictional adapter check](../four_provider_study/diagnosis_benchmark.csv) · [First operational-summary adapter check](../four_provider_study_operational/diagnosis_benchmark.csv)

## Measured results

| Arm | Fictional Top-1 | Fictional Top-3 | Fictional MRR | Mean latency | Reference cost | Operational-summary Top-1 |
|---|---:|---:|---:|---:|---:|---:|
| GPT | 6/9 | 9/9 | 0.833 | 4.56 s | $0.00816 | 3/3 |
| Gemini | 7/9 | 9/9 | 0.889 | 1.92 s | $0.00901 | 3/3 |
| Claude | 7/9 | 8/9 | 0.833 | 5.34 s | $0.03616 | 3/3 |
| Llama | 4/9 | 9/9 | 0.704 | 4.65 s | $0.00216 | 3/3 |
| Four-model ensemble | 6/9 | 9/9 | 0.833 | 6.08 s | $0.05548 | 3/3 |

Gemini and Claude tied for the highest Top-1 score on the nine fictional cases.
The ensemble ranked the expected component first in six and in its top three
in all nine. All four individual providers and the ensemble ranked the expected
component first for the three operational summaries. Those summaries contain
strong localization clues. This is a small diagnosis study.

The latency column for the ensemble estimates parallel member calls plus
measured voting time. The reference cost sums uncached token estimates from
the four members. It is not an invoice, and the ensemble did not make extra
provider calls. The Llama estimate uses OpenRouter's listed model rates, which
can differ from the rates of the provider selected for a request. [Gemini rates](https://ai.google.dev/gemini-api/docs/pricing) · [Llama model rates](https://openrouter.ai/meta-llama/llama-3.3-70b-instruct)

## Proposal and deployment scope

The offline policy replay approved all ten proposals across the two fictional
cases with reviewed repair recipes. The other 35 arm-case pairs had no approved
fixture recipe and made no submission. No fixture was executed on Kubernetes.

The hosted operational comparison used short categorical summaries and synthetic
aliases. Raw telemetry, real cluster identifiers, credentials, and witness rows
stayed local. The earlier Kubernetes pilot and rollback runs supply operational
evidence. This four-model experiment measures diagnosis, so it cannot establish
which model yields better deployed recovery. [Local recovery and rollback](../two_provider_study/paper_evaluation.md)

## Reproduce

Run the scripts from the integration checkout with that checkout on PYTHONPATH.
Point --env at the local ignored file holding the four keys. Each output
directory must be new.

```powershell
$env:PYTHONPATH = (Get-Location).Path
python results/member34/reproduction/run_four_provider_study.py --env <local-env-file> --output <new-fixture-output>
python results/member34/reproduction/replay_two_provider_policy.py <new-fixture-output>
python results/member34/reproduction/run_four_provider_study.py --env <local-env-file> --output <new-operational-output> --operational-summaries
```

- [Fictional benchmark](diagnosis_benchmark.csv)
- [Operational-summary benchmark](../four_provider_ranked_operational/diagnosis_benchmark.csv)
- [Policy replay](policy_replay.csv)
- [Validated aggregates](result_summary.json)
