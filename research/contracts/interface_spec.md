# VeriMLOps interface specification v1

Schema version `1.0.0` freezes the first Member 1 exchange format. All external
records use JSON, UTC-aware timestamps, opaque identifiers, SHA-256 content
identities, episode context, source provenance, and an explicit `synthetic` flag.
Unknown fields, unknown action tags, nonstandard JSON numbers, duplicate keys,
naive timestamps, and inconsistent nested episode contexts are rejected.

## Trust boundaries

Member 2 supplies `RankedDiagnosis` records for Track A. Historical localization
uses the `TRACK_A` arm and is not a recovery outcome.

Member 3 supplies `StateSnapshot`, `DatasetManifest`, and `ProbeWindow` records,
and implements the typed `Executor` and `ProbeSource` protocols. The executor
receives only an `ExecutionRequest`; it never receives generated shell text.

Member 4 receives the serialized public `IncidentBundle` and returns a
`RankedDiagnosis` plus `ActionProposal`. The public incident contains opaque
diagnostic evidence references. It has no fields for injected root-cause truth,
audit labels, or verifier judgments. This structural rule does not sanitize data
inside Member 3's referenced logs; the telemetry producer must remove secrets and
label leakage before publishing each digest-addressed diagnostic artifact.

Member 1 creates `PolicyDecision`, `ExecutionRequest`, `VerificationDecision`,
`CompensationPlan`, `RecoveryOutcome`, and `EpisodeResult`. The final evaluator
alone may create `FinalAudit` records, identified by source
`independent-evaluator`.

## Action vocabulary

The frozen action tags are:

- `ROUTE_TO_APPROVED_MODEL_REVISION`
- `RESTORE_APPROVED_CONFIGURATION`
- `ROLLBACK_APPROVED_DEPLOYMENT`
- `RESTART_APPROVED_WORKLOAD`

Each action names a Deployment resource and expected immutable identity. Actions
carry fields, never commands. Route-model actions can change only the model digest;
configuration actions cannot change image or model identity. Policy decisions bind
the entire proposal fingerprint and checkpoint. A dry-run execution response must
state `NOT_APPLIED`; a timeout cannot claim that no mutation occurred.

`configs/action_vocabulary.v1.yaml` is the reviewed vocabulary snapshot. Contract
validation requires it to match the Python discriminated union exactly. Detailed
authorization constraints are deliberately deferred to the Step 4 policy engine.

## Versioning

Adding optional fields may use a compatible minor schema revision after review.
Changing meaning, required fields, enumerations, or trust boundaries requires a
new major schema directory and adapters for old records. Consumers must reject
unrecognized schema versions.

## Current limit

Step 2 validates interchange and synthetic adapters. It does not implement policy
evaluation, recovery verification, journaling, or Kubernetes execution. Those are
Steps 3 and 4. A synthetic adapter result is never evidence of live recovery.
