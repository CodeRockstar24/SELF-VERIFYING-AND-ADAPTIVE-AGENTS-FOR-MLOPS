# Step 2 completion report: contracts and integration boundaries

Step 2 is complete. This report describes executable contract work; it does not
claim that the verifier, controller, Kubernetes executor, or recovery system is
implemented.

## Implemented

- Strict Pydantic v2 records for incidents, evidence, ranked diagnoses, actions,
  authorization, state snapshots, execution results, probe observations/windows,
  verification decisions, compensation, outcomes, scenarios, and episodes.
- Schema version `1.0.0`, opaque identifiers, aware timestamps, SHA-256 identities,
  episode context, provenance, explicit synthetic labeling, frozen records,
  rejected extra fields, duplicate JSON-key detection, and an 8 MiB wire limit.
- A discriminated four-action vocabulary frozen in
  `configs/action_vocabulary.v1.yaml`. Typed actions contain no executable command.
- Proposal-to-policy fingerprint binding, checkpoint binding, dry-run semantics,
  timeout ambiguity, state consistency, dataset partition isolation, and final
  evaluator source constraints.
- Provider-independent `Proposer`, `Executor`, and `ProbeSource` protocols.
- Deterministic synthetic proposer, executor, and probe source. The fake executor
  supports preflight conflicts, dry runs, state transitions, and idempotent replay.
- Sixteen generated JSON Schemas and sixteen explicitly synthetic JSON examples,
  including a complete episode. Export and validation scripts detect drift.
- Interface and trust-boundary documentation for Members 2, 3, and 4.

## Validation performed

The final local run on Python 3.14.10 produced:

- 23 passing tests.
- 80% line/branch aggregate coverage for the contract and adapter packages.
- Ruff lint and formatting: pass.
- Strict mypy checking: pass for 23 source files.
- Dependency consistency (`pip check`): pass.
- 16 schema exports and 16 synthetic examples: deterministic validation pass.
- Synthetic dry-run demo: `DRY_RUN` with `NOT_APPLIED` mutation state.
- Logical measured storage: approximately 0.514 GB against the 5 GB cap.

Evidence files are under `artifacts/step2/`, including JUnit XML, coverage JSON,
and the latest storage report. Generated artifacts are ignored by Git.

## Boundaries and limitations

The proposer input structurally excludes fault truth, audit records, and verifier
judgments. Opaque evidence references still depend on Member 3 sanitizing the
underlying logs and telemetry; a schema cannot detect labels embedded inside log
text that it never reads.

The adapters are explicitly synthetic. Their passing tests establish local
contract behavior only. They do not prove real Kubernetes authorization, rollback,
service recovery, prediction-quality preservation, or experimental superiority.
Step 3 will implement the independent verifier and its three-valued sustained
evidence logic. Step 4 will implement policy and durable recovery behavior.
