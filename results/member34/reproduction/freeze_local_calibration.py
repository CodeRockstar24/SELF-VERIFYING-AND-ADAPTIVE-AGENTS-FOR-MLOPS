
import hashlib
import json
import math
import random
import statistics
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import httpx
import yaml

from verimlops.adapters.kubernetes_state import KubernetesState, configuration_digest, get_deployment
from verimlops.adapters.verified_live_probes import VerifiedLiveProbeSource, ready_pod_uids
from verimlops.contracts.common import EpisodeContext, fingerprint
from verimlops.verification.config import load_verification_config
from verimlops.verification.engine import IndependentVerifier

def dump(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")

private = Path("load_testing/private")
root = private / "full-benchmark-v1"
root.mkdir(exist_ok=True)
source = private / "yellow_tripdata_2025-09.parquet"
witness = private / "witness_seed101.json"
base_url = "http://127.0.0.1:18000"
manifest_path = Path("ml_pipeline/manifests/dataset_partitions_2025.json")

healthy_http = httpx.get(f"{base_url}/version", timeout=5).raise_for_status().json()
assert healthy_http["model"] == "xgboost" and healthy_http["serving_pod_uid"]
state = KubernetesState(base_url=base_url)
context = EpisodeContext(incident_id="benchmark-clean-baseline",scenario_id="benchmark-baseline",
                         experiment_arm="B4",workload_seed=101)
healthy = state.snapshot(context)
assert healthy_http["serving_pod_uid"] in ready_pod_uids(healthy)
assert healthy.identity.model_digest == "sha256:" + hashlib.sha256(
    Path("ml_pipeline/models/xgboost.json").read_bytes()).hexdigest()

with duckdb.connect() as db:
    rows = db.execute("""
        WITH trips AS (
            SELECT DISTINCT tpep_pickup_datetime AS pickup, PULocationID AS location,
                 date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) AS duration
            FROM read_parquet(?)
            WHERE tpep_pickup_datetime >= TIMESTAMP '2025-09-01'
              AND tpep_pickup_datetime < TIMESTAMP '2025-10-01'
              AND PULocationID BETWEEN 1 AND 263
              AND date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) BETWEEN 60 AND 7200
        )
        SELECT pickup, location, duration FROM trips
        ORDER BY hash(pickup, location, duration, 301), pickup, location, duration
        LIMIT 400
    """,[str(source)]).fetchall()
assert len(rows) == 400
records = [{"example_id":hashlib.sha256(f"{t.isoformat()}|{loc}|{secs}".encode()).hexdigest(),
            "pickup_datetime":t.isoformat(),"pickup_location_id":loc,"target_seconds":secs}
           for t,loc,secs in rows]
cal_data = root/"calibration_workload.json"
dump(cal_data, {"partition":"calibration","seed":301,"records":records})
config_path = root / "verification.frozen.yaml"
cal_path = root / "calibration_raw.json"
if not cal_path.exists():
    subprocess.run([sys.executable,"load_testing/run_workload.py","--workload",str(cal_data),
                   "--output",str(cal_path),"--duration","30","--url",base_url],check=True,timeout=90)
raw = json.loads(cal_path.read_text(encoding="utf-8"))
assert len(raw["observations"]) == len(rows)
assert all(row["status"]=="SUCCESS" and row["model_digest"]==healthy.identity.model_digest
           and row["serving_pod_uid"]==healthy_http["serving_pod_uid"] for row in raw["observations"])
errors = [abs(row["predicted_seconds"]-row["target_seconds"]) for row in raw["observations"]]
# Local pilot calibration, frozen before these recovery runs. Absolute threshold:
# 95th percentile of 2,000 resampled 200-trip means plus a 10% practical margin.
rng = random.Random(301)
means = sorted(statistics.mean(rng.choices(errors,k=200)) for _ in range(2000))
upper = means[math.ceil(len(means)*0.95)-1]
ceiling = math.ceil(upper*1.10)
config = load_verification_config("configs/verification.v1.yaml").model_dump(mode="json")
config["policy_version"] = "verification-local-pilot-frozen-v1"
config["regression_quality"].update(calibration_status="FROZEN",witness_mae_ceiling_seconds=float(ceiling),
                                    maximum_relative_mae_degradation=0.10)
config_path.write_text(yaml.safe_dump(config),encoding="utf-8")
dump(root/"calibration_summary.json", {
    "method":"September 2025 disjoint calibration split; P95 of 2000 bootstrap means of 200 errors plus 10% margin.",
    "seed":301,"calibration_size":len(rows),"absolute_mae_ceiling_seconds":ceiling,
    "maximum_relative_mae_degradation":0.1,
    "mae_seconds":raw["summary"]["mae_seconds"],"rmse_seconds":raw["summary"]["rmse_seconds"],
    "source":"NYC TLC September 2025 Yellow Taxi Trip Records",
    "source_sha256":hashlib.sha256(source.read_bytes()).hexdigest(),
    "witness_sha256":hashlib.sha256(witness.read_bytes()).hexdigest(),
    "scope":"Local pilot config. No audit records used.",
})
deployment = get_deployment()
assert configuration_digest(deployment) == healthy.identity.configuration_digest
identity = healthy.identity
finger = fingerprint(identity)
f1 = private/"faults/F1"
f1.mkdir(parents=True, exist_ok=True)
dump(f1/"candidate_recovery_identity.json",identity.model_dump(mode="json"))
dump(private/"approved_specs.json",{finger:deployment["spec"]})
(f1/"policy.integration.yaml").write_text(yaml.safe_dump({
    "policy_version":"local-three-fault-pilot-v1","allowed_namespaces":["verimlops-research"],
    "allowed_resources":["Deployment/taxi-inference"],"approved_image_digests":[identity.image_digest],
    "approved_model_digests":[identity.model_digest],"approved_feature_schema_digests":[identity.feature_schema_digest],
    "approved_configuration_digests":[identity.configuration_digest],"known_good_identity_digests":[finger],
    "allow_restart":False,"maximum_attempts":2,"incident_deadline_seconds":600,"authorization_ttl_seconds":30,
}), encoding="utf-8")
dump(root/"healthy_snapshot.json",healthy.model_dump(mode="json"))
probes = VerifiedLiveProbeSource(state=state,base_url=base_url,workload_path=witness,config_path=config_path)
summary, window = probes.collect_typed_window(context,healthy,root/"baseline","baseline",
                                               60,202,datetime.now(UTC))
verification = IndependentVerifier(probes.config).evaluate_window(
    window, evaluated_at=datetime.now(UTC),clean_witness_mae_seconds=summary["summary"]["mae_seconds"],
    clean_throughput_rps=summary["summary"]["successful_throughput_rps"],
)
dump(root/"clean_verification.json",verification.model_dump(mode="json"))
print("Clean pilot gate",verification.status,"locked absolute MAE ceiling",ceiling,flush=True)
assert verification.status == "PASS"

