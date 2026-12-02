# Limitations and claims boundary

- The current executor, probe source, and episode are synthetic test fixtures.
- No Kubernetes cluster, Docker service, complete NYC TLC dataset, live telemetry,
  or production LLM is installed or exercised in this Member 1 workspace.
- The shipped regression-quality thresholds are intentionally uncalibrated and
  fail closed. Member 3 must supply a clean witness distribution before live use.
- SQLite durability protects one Member 1 process; a distributed deployment needs
  a cluster-grade lease and journal with equivalent semantics.
- The policy checks typed identities and preconditions, but the real restricted
  executor must enforce them again at the Kubernetes boundary.
- The target matrix is not an executed experiment and is not a power analysis.
- Unit tests support correctness of the implemented logic, not claims of real
  recovery effectiveness, model superiority, or generalization.
- The action vocabulary excludes open-ended shell commands and many legitimate
  operational repairs; this trades coverage for auditability.

