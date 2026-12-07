# Research questions and hypotheses

## RQ1 — Independent verification

How does policy-controlled, sustained independent verification affect verified
recovery and false acceptance compared with direct execution and single-window
checking?

- H1a: the full verifier reduces false acceptance relative to direct execution.
- H1b: stricter evidence may increase `INCONCLUSIVE` outcomes or recovery time.

## RQ2 — State-safe compensation

When a proposed repair is ineffective or harmful, how often does checkpoint-bound
compensation restore the known-good configuration and a healthy service?

- H2a: compensation increases configuration restoration.
- H2b: restoration and recovery remain separate outcomes; a restored identity is
  not sufficient evidence of service health.

## RQ3 — Predictive-quality preservation

Does adding a frozen regression-quality gate detect operationally healthy but
predictively degraded deployments?

- H3: a calibrated MAE-degradation gate reduces acceptance of bad model or feature
  changes compared with infrastructure-only checks.

## RQ4 — Proposal strategy

Under identical controller and verifier controls, how do deterministic,
single-model, collaborative, and historical-localization-assisted proposals
differ in verified recovery, time, and cost?

These are hypotheses to test, not results. RQ4 must not attribute controller
behavior to the LLM and must use matched scenarios.

