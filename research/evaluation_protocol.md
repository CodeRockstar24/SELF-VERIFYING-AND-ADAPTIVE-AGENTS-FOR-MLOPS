# Evaluation protocol

1. Freeze software revision, dependency lock, schemas, policy, verification
   thresholds, dataset/model identities, fault manifests, workload, and seeds.
2. Calibrate regression-quality thresholds using only the designated clean
   calibration split. Do not tune them on audit episodes.
3. Materialize matched blocks from fault family, severity, and workload seed.
4. Randomize arm order inside each block. Reset the namespace and verify the clean
   checkpoint before every episode.
5. Inject exactly one declared fault, confirm it through the fault-injector record,
   and start the fixed serving horizon.
6. Give every arm the same bounded evidence. Keep proposer, controller, executor,
   verifier, and final auditor roles separate.
7. Record all decisions as validated contracts. Count only autonomous actions
   within the horizon; operator cleanup is recorded but never scored as recovery.
8. Require non-overlapping verifier windows plus the soak summary. Treat missing or
   stale evidence as `INCONCLUSIVE`, never `PASS`.
9. Run the hidden final audit after the controller stops. Preserve unsuccessful,
   timed-out, and rejected episodes in the denominator.
10. Validate and replay JSONL before analysis. Report exact denominators,
    restricted horizon, paired differences, matched bootstrap intervals, seeds,
    and all exclusions.

Healthy-control episodes follow the same protocol without fault injection and are
used to measure unnecessary actions and compensation. The target matrix in
`experiments/scenarios/target_matrix.v1.yaml` is explicitly
`PROPOSED_NOT_EXECUTED`.

