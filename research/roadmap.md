# Member 1 roadmap

1. **Local setup**: install Python and essential CPU packages; create structure,
   README, VS Code settings, dependency lock, and setup/storage checks.
2. **Contracts**: implement validated incident, proposal, evidence, state, and
   outcome schemas; build explicitly simulated teammate adapters and contract tests.
3. **Verifier**: implement independent health, state, and regression-quality gates,
   PASS/FAIL/INCONCLUSIVE decisions, freshness checks, and sustained evidence windows.
4. **Controller and recovery**: implement allowlisted authorization, durable action
   journal, checkpoints, leases/idempotency, bounded retries, compensation, and
   escalation. Exercise failure cases with local simulations.
5. **Evaluation and documentation**: implement replayable scenarios, matched arms,
   hidden audit, metrics, analysis, research writing, and teammate integration guides.

All five local implementation steps are complete. Steps 3-5 provide executable
verifier, controller/recovery, replay/evaluation, tests, and methodology artifacts.
This means the Member 1 software is ready for teammate integration; it does not
mean the proposed 640-run experiment has been executed.

Live Kubernetes tests are an additional integration dependency on the team testbed.
A simulated rollback cannot establish that a real deployment recovered.
