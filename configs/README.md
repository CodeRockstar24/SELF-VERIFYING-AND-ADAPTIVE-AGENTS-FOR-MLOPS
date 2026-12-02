# Versioned configuration

`action_vocabulary.v1.yaml` defines bounded actions. `policy.v1.yaml` contains the
local allowlist and limits. `verification.v1.yaml` contains evidence gates. Its ML
quality thresholds intentionally remain `REQUIRED` until clean-data calibration.
Keep secrets and real cluster credentials out of this directory.
