# Novelty and claims register

## Claim under evaluation

The proposed contribution is an independently implemented combination of
deterministic authorization, external sustained verification, regression-quality
preservation, immutable state reconciliation, and independently verified
compensation for LLM-guided MLOps remediation.

This is an engineering and empirical hypothesis, not a claim that VeriMLOps is the
first autonomous remediation system. MicroRemed/ThinkRemed, E2E-REME, GuardedAct,
VeriOps-Agent, and autonomous-cloud frameworks require direct feature comparison
before any narrower novelty statement is finalized.

## Supported by this repository

- Strict versioned records reject unknown fields and uncontrolled actions.
- Policy authorization is deterministic and proposal-fingerprint-bound.
- Execution intent is durable and idempotent in the local SQLite journal.
- Verification distinguishes `PASS`, `FAIL`, and `INCONCLUSIVE` and requires
  sustained evidence.
- Missing regression calibration fails closed.
- Compensation targets an immutable checkpoint and is verified separately.
- Metrics preserve unsuccessful episodes in their denominators and time horizon.
- Unit/contract checks and a synthetic replay path are executable locally.

## Proposed but not yet experimentally supported

- The controls reduce false acceptance in the live taxi MLOps testbed.
- Compensation improves safe recovery without excessive unnecessary rollback.
- The regression-quality gate catches harmful changes missed by service-health
  checks.
- Collaborative proposals outperform single-model or deterministic baselines once
  the controller is held constant.

## Claims explicitly excluded

- First autonomous microservice remediation or first verification loop.
- Production readiness or Kubernetes safety based on local fake adapters.
- Superiority to prior work before matched experiments and primary-source review.
- Recovery rates, latency, cost, or predictive-quality results not produced by the
  frozen experimental protocol.

