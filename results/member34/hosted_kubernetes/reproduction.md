# Reproduce the hosted-model Kubernetes evaluation

Use the repository root with the pretrained local platform, the approved XGBoost
checkpoint, the seed-101 witness sample, and the frozen verification settings.
Follow the platform guide through witness preparation and baseline calibration.
The hosted benchmark uses provider credentials for Llama and the other three models.
[Local platform preparation](../reproduction/README.md)

1. From the integration root, install the project's Python dependencies with
   `python -m pip install -e ".[dev,member4,research]" duckdb`.
2. Start the existing local k3d cluster and loopback API forwarding on port
   18000. Confirm the taxi API is ready and serves XGBoost before any fault.
3. Use the restricted executor kubeconfig in the ignored
   `load_testing/private` directory. Confirm the service account can patch
   the inference deployment and is denied patch access to the feature
   deployment and read access to Secrets.
4. Put the four provider credentials and model choices in the ignored local
   environment file. [Provider configuration](../../../member4/README.md)
5. Run the complete matrix with a fresh run ID and a distinct results directory.
   The launcher records an outcome and confirms reset before starting the next
   episode. It uses the same 202-request fault workload and sustained verification
   gates for each setup. The whole matrix runs sequentially on one deployment.

````powershell
$env:PYTHONPATH = (Get-Location).Path
python results/member34/reproduction/run_live_episode_matrix.py --env <local-env-file> --run-id <new-run-id> --output <results-directory>
````

The outbound provider worker receives seven categorical flags. It renders
fixed phrases and pseudonymous component names. Raw logs, metric values,
Kubernetes configuration, and witness rows stay under the local work area.
The model cannot authorize a repair. The independent policy controller receives
the typed proposal, and only the restricted executor can mutate the deployment.
The independent verifier uses two 60-second windows and a 120-second soak.
An explicit reset after the recorded outcome is setup for the next trial.

The CSV records fault outcomes, controller decisions, and verifier results.
The JSONL contains validated episode records that include provider usage and
any proposal, execution, or compensation records.

To run the evaluator-only audit, obtain the December 2025 NYC Yellow Taxi parquet
and save it to `load_testing/private/yellow_tripdata_2025-12.parquet`.
The audit evaluates the approved deployment after all 15 episodes have been
recorded and reset. Raw audit data remain local. [NYC TLC trip data](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page)

````powershell
python results/member34/reproduction/audit_final_deployment.py --episode-results <results-directory>/episode_results.jsonl --output <results-directory>/final_audit.json
python results/member34/reproduction/report_live_episode_matrix.py <results-directory>
````
