# Source analysis and Step 2 decisions

## Supplied research foundation

The supplied ThinkFL v2 paper describes microservice failure localization rather
than runtime repair. It uses lightweight-model reinforcement fine-tuning,
Recursion-of-Thought tool exploration, progressive GRPO training, and a
multi-factor localization grader. Its published evaluation concerns localization
quality and latency. The training-time grader is not an independent operational
recovery verifier.

The earlier Member 1 methodology proposes a separate deterministic controller,
external probes, immutable state identities, checkpoints, idempotency, and final
audit. Its concrete testbed uses Cloud Run and digit classification. The latest
master brief supersedes those platform choices with local k3d/Kubernetes, Docker
microservices, NYC TLC taxi-duration regression, MLflow, and OpenTelemetry-based
observability. This repository therefore preserves the principles and replaces
cloud revisions/classification accuracy with Kubernetes state contracts and
regression-quality records.

The course guidelines require a recent software-engineering/LLM research basis,
replication, an experimental extension, a conventional research report, and clear
threats to validity. Step 2 supports reproducibility through frozen schemas and
synthetic fixtures. It does not constitute replication or experimental results.

## Repository audit

Before Step 1 the workspace contained only a broken virtual environment. Steps 1-5
now provide the isolated Python project, strict contracts, generated schemas,
independent verifier, policy/controller, durable journal, compensation, replayable
evaluation, research documentation, and deterministic synthetic test adapters.
Live cluster integration and experiments remain pending.

## Dependencies and ownership

- Member 2 exports historical diagnoses through `RankedDiagnosis`.
- Member 3 exports state, dataset manifests, and external probe windows and later
  implements the restricted executor boundary.
- Member 4 consumes public incidents and exports diagnoses/proposals independent of
  provider choice.
- Member 1 owns authorization, verification, recovery outcomes, final evaluation,
  and validation of all boundaries.

## Claims status

Supported here: records reject extra fields and unknown actions; authorization is
bound to a complete proposal fingerprint; dataset roles and proposer/audit fields
are structurally separated; synthetic adapters are deterministic and typed;
verification fails closed on missing/calibration evidence; intent is journaled;
and compensation is checkpoint-bound and independently verified.

Proposed: this architecture will improve safe independent verification and
state-safe compensation in the team testbed.

Unverified: real Kubernetes compatibility, live rollback, recovery rates,
prediction-quality preservation, comparative LLM performance, and novelty relative
to the full remediation literature. No measured result is claimed.
