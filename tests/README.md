# Tests

- `unit/`: verifier/controller/recovery logic and failure paths.
- `contracts/`: schema validation and teammate interface conformance.
- `integration/`: component integration; mark isolated testbed tests as `live`.

Contract tests cover strict parsing, boundary isolation, state and partition
invariants, and deterministic adapters. Unit tests cover verifier gates, sustained
evidence, policy rejection, journal replay/conflicts, lease release, recovery,
compensation, metrics, bootstrapping, and corrupt replay. These tests do not
establish live recovery.
