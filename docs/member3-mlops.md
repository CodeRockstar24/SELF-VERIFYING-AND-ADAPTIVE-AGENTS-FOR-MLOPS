# Member 3 — MLOps and Kubernetes

## Project: VeriMLOps

This report describes the initial Member 3 implementation and its preliminary measurements. The team later completed sustained recovery runs and published them in the [final live Kubernetes benchmark](../results/member34/hosted_kubernetes/experiment_summary.md).

### 1. Dataset Preparation

The full 2025 NYC Yellow Taxi dataset was processed
without arbitrary sampling.

- Original records: 48,722,602
- Cleaned records: 48,176,268
- Data retention: 98.88%

Temporal partitions:

| Partition | Records |
|---|---:|
| Training | 31,255,400 |
| Calibration | 4,193,840 |
| Witness | 8,480,052 |
| Audit | 4,246,976 |

Dataset integrity hashes and partition manifests
were generated. Audit data is excluded from
the recovery workflow.

### 2. Model Training

XGBoost, LightGBM and a mean-duration baseline
were trained using weighted feature-group aggregation.

| Model | MAE (seconds) | RMSE (seconds) |
|---|---:|---:|
| XGBoost | 532.02 | 1632.13 |
| LightGBM | 538.19 | 1633.73 |
| Baseline | 618.59 | 1698.08 |

XGBoost was selected as the primary model.
Its calibration MAE was approximately 13.99%
lower than the baseline.

Local MLflow experiment tracking was completed.

### 3. Kubernetes Infrastructure

The local environment uses Docker and k3d.

Implemented components:

- Taxi API microservice
- Feature transformation microservice
- Model inference microservice
- Kubernetes deployments and services
- Health and readiness probes
- CPU and memory resource limits
- Training worker manifest
- Persistent storage configuration
- Restricted executor service account and RBAC

### 4. Observability

Implemented:

- OpenTelemetry
- Prometheus
- Grafana
- Jaeger
- Structured application logs
- Request and trace identifiers
- Request latency and throughput metrics
- Model and feature schema version reporting

The initial telemetry exercise completed
50 out of 50 prediction requests successfully.

### 5. Fault Injection

| Fault | Implementation status |
|---|---|
| F1 Wrong model | Live injection and routing recovery demonstrated |
| F2 Feature mismatch | Implemented and compiled |
| F3 Dependency outage | Implemented and compiled |
| F4 Inference latency | Application-level delay implemented |
| F5 Resource pressure | Implemented and compiled |
| F6 Training configuration | Training fault launcher implemented |
| F7 Bad model promotion | Partial model substitution simulation |
| F8 Deployment configuration | Implemented and compiled |

LOW and HIGH severity configurations are provided.
Severity levels have not been empirically calibrated.

The fault manager records deployment evidence and
supports restoration of original deployment specifications.

### 6. Kubernetes Recovery Executor

Implemented:

- Policy-authorized model routing
- Authorization expiration checks
- Resource-version conflict detection
- Server-side dry-run preflight
- Process-local idempotency
- Post-action identity verification
- Approved configuration restoration
- Same-image deployment rollback
- Policy-restricted workload restart
- Approved specification catalog support

Restricted RBAC permissions were confirmed:

- Patch taxi-inference: allowed
- Patch taxi-api: denied
- Read secrets: denied

Model routing was demonstrated live before the
additional executor actions were implemented.
The additional actions have passed source compilation
but have not been demonstrated through live execution.

### 7. Preliminary Recovery Results

| Window | Error rate | P95 latency (ms) |
|---|---:|---:|
| Healthy | 0.00% | 135.80 |
| Faulty 1 | 27.33% | 5021.33 |
| Faulty 2 | 59.33% | 109.97 |
| Recovery 1 | 0.00% | 2129.94 |
| Recovery 2 | 5.67% | 3123.83 |
| Recovery soak | 0.00% | 179.48 |

The approved XGBoost identity was restored through
a policy-authorized Kubernetes action.

However, the recovery windows did not consistently
satisfy the latency and error-rate thresholds.

The soak used a reduced offered request rate.

Overall sustained recovery remains unresolved.
These results are preliminary and must not be
reported as successful formal verification.

### 8. Controller Integration

Integration entry point:

    src/verimlops/adapters/live_integration.py

The build_live_executor function returns:

- KubernetesState
- KubernetesExecutor
- PolicyConfig

The integration uses the existing typed action
contracts and independent policy controller.

No changes were made to the teammate-owned
recovery controller.

### 9. Outstanding Limitations

- Centralized MLflow server startup remains unresolved.
- MinIO deployment was blocked by image registry access.
- Kubernetes training worker execution remains unverified.
- F4 uses application-level latency instead of Toxiproxy.
- F7 does not implement actual registry promotion.
- Remaining fault scenarios require live validation.
- Cross-image rollback is unsupported.
- Restart is disabled under the existing policy.
- State observation requires a stable, ready deployment.
- Executor idempotency is process-local.
- Formal sustained recovery verification remains unresolved.
- Fully automated live controller integration is pending.
- Restricted credentials and approved local recovery
  configuration files must be provisioned per environment.

### 10. Repository Structure

    ml_pipeline/
    services/
    infrastructure/kubernetes/
    infrastructure/grafana/
    infrastructure/mlflow/
    infrastructure/training/
    fault_injection/
    load_testing/
    src/verimlops/adapters/

Raw datasets, trained model binaries, credentials,
local databases and private experiment evidence
are excluded from version control.
