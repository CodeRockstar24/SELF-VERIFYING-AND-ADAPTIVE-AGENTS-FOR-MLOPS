# Research methodology

## 1. Objective and scope

VeriMLOps investigates whether an LLM-guided MLOps system can diagnose a fault,
propose a bounded corrective action, and recover without allowing the proposing
model to judge its own success. Member 1 implements the deterministic boundary:
typed records, policy authorization, durable execution intent, independent
verification, state-safe compensation, and episode-level evaluation.

This repository separates two experiments. Track A evaluates historical failure
localization using ranked entities and Recall@k/MRR. Track B evaluates live
remediation of a taxi trip-duration regression service. Historical localization
does not establish operational recovery, and the two result sets must be reported
separately.

## 2. System and trust model

The diagnosis/proposal agent is untrusted with respect to authorization and final
success. It can only submit a versioned `ActionProposal`. The independent
controller checks that proposal against a frozen policy and a fresh state
checkpoint, records intent, and invokes a namespace-restricted executor. The
verifier consumes external probe evidence rather than the agent's explanation.

The controlled action vocabulary is deliberately small: deployment identity
rollback, model rollback, feature-schema rollback, configuration rollback, and a
policy-controlled restart. Image, model, feature, and configuration identities are
content digests. Authorization is bound to the complete proposal fingerprint and
expires. A resource lease, an idempotency key, and a durable SQLite action journal
prevent concurrent or ambiguous replay in the Member 1 process.

The local executor in this repository is a deterministic test double. Member 3's
real executor must independently enforce the namespace, resource, preconditions,
and approved digests. The final target is an isolated Kubernetes testbed; Docker
and Kubernetes are not required for the CPU-only Member 1 unit implementation.

## 3. Independent verification

For a probe window \(W\), the verifier evaluates freshness \(F\), desired state
\(S\), latency \(L\), error rate \(E\), throughput \(T\), and predictive quality
\(Q\):

\[
G(W) = F(W) \land S(W) \land L(W) \land E(W) \land T(W) \land Q(W).
\]

The decision is `PASS` only when every configured gate passes. An observed
threshold violation is `FAIL`. Missing, stale, incomplete, or uncalibrated
evidence is `INCONCLUSIVE`; it never silently becomes success. The default local
policy requires a 60-second window, at least 200 offered requests, error rate at
most 1%, p95 latency at most 500 ms, throughput ratio at least 0.95, at least 100
distinct witness examples, and evidence no older than 15 seconds.

For witness pairs \((y_i, \hat y_i)\), regression quality uses:

\[
MAE = \frac{1}{n}\sum_i |y_i-\hat y_i|, \qquad
RMSE = \sqrt{\frac{1}{n}\sum_i(y_i-\hat y_i)^2}.
\]

Relative degradation is \((MAE_{candidate}-MAE_{clean})/MAE_{clean}\). The
repository intentionally ships with quality thresholds marked `REQUIRED`, not
guessed. Until thresholds are calibrated using Member 3's clean validation
distribution and frozen in configuration, the quality gate returns
`INCONCLUSIVE`.

A recovery requires two non-overlapping passing windows and a 120-second soak
summary for the same context and resource. This resists transient success and
guards against stale evidence reuse.

### Algorithm 1: sustained independent verification

```text
INPUT: consecutive windows W, soak summary S, frozen policy P
REQUIRE: all evidence has one incident/run/resource identity
REQUIRE: windows are non-overlapping and span P.soak_duration
FOR each required window w:
    d <- evaluate freshness, desired state, workload, errors,
                  latency, throughput, and regression quality
    IF d is FAIL: return FAIL
    IF d is INCONCLUSIVE: return INCONCLUSIVE
evaluate the same gates on S and require fresh final evidence
return PASS only when every required decision is PASS
```

## 4. Authorization, execution, and compensation

The policy controller rejects proposals outside the allowed namespace/resource,
after the deadline, above the retry bound, with a stale or mismatched checkpoint,
or with an unapproved target digest. Restart is disabled by default. Before the
executor is called, the controller writes an intent record under the proposal's
idempotency key. Repeated identical requests replay the recorded execution;
different payloads using the same key are rejected.

If an applied action does not achieve independent sustained verification, the
controller constructs a compensation action from the immutable known-good
checkpoint. Compensation is policy-checked, executed, identity-reconciled, and
independently verified. A restored identity with unhealthy service is reported as
`RESTORED_CONFIGURATION`, not recovered. Only a passing post-compensation verifier
can produce `VERIFIED_FALLBACK`.

### Algorithm 2: bounded recovery controller

```text
INPUT: proposal A, checkpoint C, post-action evidence E
acquire resource lease or ESCALATE
authorize A against policy and C or REJECT
preflight executor or report CONFLICT
durably record intent; execute once; reconcile returned state
verify E independently
IF verification passes: return VERIFIED_RECOVERY
construct compensation to C; authorize and record it
execute compensation once; require identity == C.identity
verify fallback evidence independently
IF verification passes: return VERIFIED_FALLBACK
IF identity restored: return RESTORED_CONFIGURATION
otherwise return UNRESOLVED and escalate
```

## 5. Experimental design

Each scenario is a matched block defined by fault family, severity, and workload
seed. The proposed target matrix contains eight fault families, two severities,
five seeds, and eight arms: 80 faulty scenarios per arm and 640 intended faulty
episode runs. This is a target budget, not a completed experiment or a statistical
power calculation. Arm order must be randomized inside each block, and cleanup
must never count as autonomous recovery.

The arms isolate system components:

| Arm | Configuration | Purpose |
|---|---|---|
| B0 | No autonomous remediation | Failure-duration reference |
| B1 | Diagnosis/proposal only | Measures proposal usefulness without execution |
| B2 | Direct execution without independent gate | Estimates unsafe acceptance risk |
| B3 | Policy-controlled action, single verification window | Tests policy alone/transient success |
| B4 | Deterministic non-LLM recovery rule | Operational baseline |
| A1 | LLM proposal + policy + sustained verifier | Main independent-verification arm |
| A2 | A1 + state-safe compensation | Tests rollback contribution |
| A3 | Collaborative proposal + full Member 1 controls | Tests proposal-layer effect |

Healthy-control episodes are run separately to measure unnecessary action and
compensation. Every episode records the frozen scenario, arm, seeds, identities,
proposal, authorization, execution, verification decisions, outcome, audit, time,
and cost.

## 6. Outcomes and statistical analysis

Primary operational measures are verified recovery rate, false-acceptance rate,
and restricted mean recovery time at a fixed horizon. Failed or unresolved
episodes contribute the full horizon rather than disappearing from the time
metric. False-acceptance rate is undefined when there are no accepted recoveries.
Secondary measures include configuration restoration, healthy compensation,
inconclusive verification, proposal count, and cost. Track A reports Recall@k and
MRR only.

Comparisons use paired differences within matched scenarios. The implementation
provides a deterministic matched-scenario bootstrap confidence interval; the
random seed and resample count must be recorded. Results should report the point
estimate, interval, numerator, denominator, failures, exclusions, and horizon.
No significance or superiority claim should be made from the proposed matrix
alone.

## 7. Reproducibility and threats to validity

Versioned JSON Schemas, strict Pydantic validation, frozen YAML policies, JSONL
episode replay, deterministic fixtures, and a dependency lock support
reproduction. Secrets and full datasets are excluded from records. Synthetic
fixtures are labeled `synthetic=true`.

Internal validity is threatened by correlated faults, incomplete cleanup, and
evidence generated by the same faulty component. Construct validity is threatened
if infrastructure health is treated as ML correctness; therefore both operational
and regression-quality gates are required. External validity is limited by one
application, cluster, workload, action vocabulary, and fault injector. The local
tests establish software behavior only. Real recovery, comparative model
performance, and predictive-quality preservation remain unverified until the
team executes the frozen protocol on the isolated testbed.

