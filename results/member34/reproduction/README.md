# Reproduce the local VeriMLOps pilot

The pretrained model files from commit `40ffe61` and the live integration from commit `9203c5c` are included in the default branch. The [archived verification patch](verified_local_workflow.patch) is already applied. It binds prediction responses to independently observed pod identities and waits for the serving state to converge after rollout.

## Local Kubernetes run

1. Create a local k3d cluster named `verimlops`. Run the setup and experiment commands from the repository root.
2. Build the base image with `docker build -t verimlops-ml:local ml_pipeline`. Use `bash services/build.sh verimlops-serving:v2` and `bash services/build.sh verimlops-serving:verified-local` to build and import the two image tags used by the deployment. Create the `verimlops-research` namespace if needed, then apply `infrastructure/kubernetes/taxi-services.yaml` and `infrastructure/kubernetes/executor-rbac.yaml` to the local cluster. Keep the monitoring endpoints available on ports 9090 and 16686.
3. From the integration checkout, install with `python -m pip install -e ".[member4,dev]" duckdb` in Python 3.14. Run `python -m pytest -q tests member4/tests`. Use a restricted executor service account from `infrastructure/kubernetes/executor-rbac.yaml`. Keep its short-lived kubeconfig at `load_testing/private/executor-kubeconfig.json`. Check that it can patch `taxi-inference` and is denied access to other deployments and Secrets.
4. Put the [September and October 2025 TLC Yellow Taxi files](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) in `load_testing/private/`. Run `prepare_witness.py` from the integration checkout. The pilot reads only those two months. September is calibration, October is witness, and audit rows are held out.
5. Start a loopback port forward with `kubectl --context k3d-verimlops -n verimlops-research port-forward deployment/taxi-api 18000:8000 --address 127.0.0.1`. Start local Ollama on port 11435 with its cloud features disabled and load `llama3.1:8b`.
6. Run `python -u results/member34/reproduction/freeze_local_calibration.py` to capture the healthy model and freeze quality thresholds using the separate calibration sample. For the local Ollama pilot, run `python -u results/member34/reproduction/run_three_fault_pilot.py`. For the hosted four-model experiment, follow the [live benchmark guide](../hosted_kubernetes/reproduction.md).
7. Export the results with `python export_local_results.py --run-root load_testing/private/full-benchmark-v1 --manifest ml_pipeline/manifests/dataset_partitions_2025.json --output <results-directory>`. Use a results directory containing the synthetic benchmark CSV and hosted API check JSON.

## Synthetic provider comparison

Run `run_synthetic_provider_benchmark.py` from the integration checkout. Set `VERIMLOPS_RESULTS_WORKSPACE` to the project directory that holds `member4/.env`. It runs hosted GPT and Claude calls on three fictional cases, calls local Llama, and uses a labeled Gemini mock. The ensemble votes over those replies. The CSV uses the deadline’s B1–B4 and A3 names. Keep the synthetic scores separate from live Kubernetes recovery results.

The suite emits local evidence under `load_testing/private/`. The published results contain aggregates, validated records, and a sanitized API screenshot. Keep API keys and Kubernetes credentials in ignored local files.
