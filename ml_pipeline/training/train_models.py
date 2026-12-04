
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import time
import argparse
import os

import duckdb
import numpy as np
import lightgbm as lgb
import xgboost as xgb
import mlflow


BASE_DIR = Path(__file__).resolve().parents[1]

PARTITION_DIR = BASE_DIR / "data" / "processed" / "partitions"
MODEL_DIR = BASE_DIR / "models"
EVALUATION_DIR = BASE_DIR / "evaluation"
MANIFEST_DIR = BASE_DIR / "manifests"
TEMP_DIR = BASE_DIR / "data" / "training_temp"

TRAIN_PATH = PARTITION_DIR / "training.parquet"
CALIBRATION_PATH = PARTITION_DIR / "calibration.parquet"

FEATURES = [
    "pickup_hour",
    "pickup_day_of_week",
    "pickup_month",
    "pickup_location_id",
    "is_weekend",
]

TARGET = "trip_duration_seconds"
SEED = 42
BOOST_ROUNDS = int(os.getenv("TRAINING_BOOST_ROUNDS", "100"))

if not 1 <= BOOST_ROUNDS <= 1000:
    raise ValueError("Invalid boosting round count")


def sha256_file(path):
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(
            lambda: file.read(1024 * 1024), b""
        ):
            digest.update(chunk)

    return digest.hexdigest()


def load_grouped_data(connection, path):
    feature_sql = ", ".join(FEATURES)

    return connection.execute(
        f"""
        SELECT
            {feature_sql},
            AVG({TARGET}) AS mean_duration,
            COUNT(*) AS record_weight
        FROM read_parquet(?)
        GROUP BY {feature_sql}
        ORDER BY {feature_sql}
        """,
        [str(path)],
    ).fetchdf()


def evaluate_model(connection, model_name, model, calibration):
    print("Generating calibration predictions...", flush=True)

    X = calibration[FEATURES].to_numpy(dtype=np.float32)

    if model_name == "baseline":
        predictions = np.full(
            len(calibration),
            model["mean_duration_seconds"],
            dtype=np.float64,
        )

    elif model_name == "lightgbm":
        predictions = model.predict(X)

    elif model_name == "xgboost":
        predictions = model.predict(
            xgb.DMatrix(X, feature_names=FEATURES)
        )

    else:
        raise ValueError(model_name)

    predictions = np.asarray(
        predictions, dtype=np.float64
    )

    if not np.isfinite(predictions).all():
        raise ValueError("Non-finite predictions")

    prediction_table = calibration[FEATURES].copy()
    prediction_table["prediction"] = predictions

    connection.register(
        "calibration_predictions",
        prediction_table,
    )

    join_condition = " AND ".join(
        f"c.{feature} = p.{feature}"
        for feature in FEATURES
    )

    print(
        "Evaluating against all calibration records...",
        flush=True,
    )

    result = connection.execute(
        f"""
        WITH errors AS (
            SELECT
                c.{TARGET} - p.prediction AS error
            FROM read_parquet(?) AS c
            INNER JOIN calibration_predictions AS p
                ON {join_condition}
        )
        SELECT
            COUNT(*),
            AVG(ABS(error)),
            SQRT(AVG(error * error)),
            approx_quantile(ABS(error), 0.95)
        FROM errors
        """,
        [str(CALIBRATION_PATH)],
    ).fetchall()[0]

    connection.unregister("calibration_predictions")

    return {
        "evaluation_rows": int(result[0]),
        "mae_seconds": float(result[1]),
        "rmse_seconds": float(result[2]),
        "approximate_p95_absolute_error_seconds": float(result[3]),
    }


def train_model(model_name, training):
    X = training[FEATURES].to_numpy(dtype=np.float32)

    y = training["mean_duration"].to_numpy(
        dtype=np.float64
    )

    weights = training["record_weight"].to_numpy(
        dtype=np.float64
    )

    start = time.perf_counter()

    if model_name == "baseline":
        parameters = {
            "strategy": "weighted_training_mean",
        }

        model = {
            "model_type": "constant_mean",
            "mean_duration_seconds": float(
                np.average(y, weights=weights)
            ),
        }

        model_path = MODEL_DIR / "baseline.json"

        model_path.write_text(
            json.dumps(model, indent=4),
            encoding="utf-8",
        )

    elif model_name == "lightgbm":
        parameters = {
            "objective": "regression",
            "metric": "rmse",
            "learning_rate": 0.1,
            "num_leaves": 31,
            "max_bin": 127,
            "num_threads": 2,
            "seed": SEED,
            "deterministic": True,
            "force_col_wise": True,
            "verbosity": -1,
        }

        dataset = lgb.Dataset(
            X,
            label=y,
            weight=weights,
            feature_name=FEATURES,
        )

        model = lgb.train(
            parameters,
            dataset,
            num_boost_round=BOOST_ROUNDS,
        )

        model_path = MODEL_DIR / "lightgbm.txt"
        model.save_model(str(model_path))

        parameters["num_boost_round"] = BOOST_ROUNDS

    elif model_name == "xgboost":
        parameters = {
            "objective": "reg:squarederror",
            "eval_metric": "rmse",
            "tree_method": "hist",
            "max_depth": 6,
            "learning_rate": 0.1,
            "max_bin": 127,
            "nthread": 2,
            "seed": SEED,
            "verbosity": 0,
        }

        dataset = xgb.DMatrix(
            X,
            label=y,
            weight=weights,
            feature_names=FEATURES,
        )

        model = xgb.train(
            parameters,
            dataset,
            num_boost_round=BOOST_ROUNDS,
        )

        model_path = MODEL_DIR / "xgboost.json"
        model.save_model(str(model_path))

        parameters["num_boost_round"] = BOOST_ROUNDS

    else:
        raise ValueError(model_name)

    runtime = time.perf_counter() - start

    return model, model_path, parameters, runtime


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--model",
        required=True,
        choices=["baseline", "lightgbm", "xgboost"],
    )

    args = parser.parse_args()

    for directory in [
        MODEL_DIR,
        EVALUATION_DIR,
        TEMP_DIR,
    ]:
        directory.mkdir(parents=True, exist_ok=True)

    manifest = json.loads(
        (MANIFEST_DIR / "dataset_partitions_2025.json")
        .read_text(encoding="utf-8")
    )

    partitions = {
        item["role"]: item
        for item in manifest["partitions"]
    }

    print("Verifying training and calibration data...")

    for role, path in [
        ("training", TRAIN_PATH),
        ("calibration", CALIBRATION_PATH),
    ]:
        if sha256_file(path) != partitions[role]["sha256"]:
            raise ValueError(f"{role} checksum mismatch")

    connection = duckdb.connect()

    connection.execute(
        "SET memory_limit = '1GB'"
    ).fetchall()

    connection.execute(
        "SET threads = 2"
    ).fetchall()

    connection.execute(
        "SET temp_directory = ?",
        [str(TEMP_DIR)],
    ).fetchall()

    tracking_uri = os.environ.get(
        "MLFLOW_TRACKING_URI",
        f"sqlite:///{BASE_DIR / 'mlflow.db'}",
    )

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment("VeriMLOps-NYC-Taxi-2025")

    try:
        print("Preparing weighted training records...")

        start = time.perf_counter()

        training = load_grouped_data(
            connection,
            TRAIN_PATH,
        )

        calibration = load_grouped_data(
            connection,
            CALIBRATION_PATH,
        )

        preparation_runtime = time.perf_counter() - start

        training_rows = int(
            training["record_weight"].sum()
        )

        calibration_rows = int(
            calibration["record_weight"].sum()
        )

        if training_rows != partitions["training"]["row_count"]:
            raise ValueError("Training row count mismatch")

        if calibration_rows != partitions["calibration"]["row_count"]:
            raise ValueError("Calibration row count mismatch")

        print(f"Training records: {training_rows:,}")
        print(f"Training feature groups: {len(training):,}")
        print(f"Calibration records: {calibration_rows:,}")
        print(f"Calibration feature groups: {len(calibration):,}")

        print(
            f"\nTraining {args.model}...",
            flush=True,
        )

        with mlflow.start_run(run_name=args.model) as run:

            model, model_path, parameters, runtime = (
                train_model(args.model, training)
            )

            metrics = evaluate_model(
                connection,
                args.model,
                model,
                calibration,
            )

            if metrics["evaluation_rows"] != calibration_rows:
                raise ValueError(
                    "Incomplete calibration evaluation"
                )

            model_hash = sha256_file(model_path)

            report = {
                "model": args.model,
                "created_at": datetime.now(
                    timezone.utc
                ).isoformat(),
                "training_rows": training_rows,
                "training_feature_groups": len(training),
                "training_strategy": (
                    "weighted_feature_group_means"
                ),
                "sampling_applied": False,
                "features": FEATURES,
                "target": TARGET,
                "parameters": parameters,
                "metrics": metrics,
                "preparation_runtime_seconds": preparation_runtime,
                "training_and_save_runtime_seconds": runtime,
                "training_partition_sha256": (
                    partitions["training"]["sha256"]
                ),
                "calibration_partition_sha256": (
                    partitions["calibration"]["sha256"]
                ),
                "feature_schema_sha256": (
                    manifest["feature_schema_sha256"]
                ),
                "model_artifact": {
                    "filename": model_path.name,
                    "size_bytes": model_path.stat().st_size,
                    "sha256": model_hash,
                },
                "mlflow_run_id": run.info.run_id,
            }

            report_path = (
                EVALUATION_DIR
                / f"{args.model}_evaluation.json"
            )

            report_path.write_text(
                json.dumps(report, indent=4),
                encoding="utf-8",
            )

            mlflow.log_params(parameters)

            mlflow.log_param(
                "training_strategy",
                report["training_strategy"],
            )

            mlflow.log_param(
                "feature_schema_sha256",
                report["feature_schema_sha256"],
            )

            mlflow.log_metrics({
                **metrics,
                "training_rows": training_rows,
                "training_feature_groups": len(training),
                "preparation_runtime_seconds": preparation_runtime,
                "training_and_save_runtime_seconds": runtime,
                "model_size_bytes": model_path.stat().st_size,
            })

            mlflow.set_tag("model_sha256", model_hash)

            mlflow.log_artifact(
                str(model_path),
                artifact_path="model",
            )

            mlflow.log_artifact(
                str(report_path),
                artifact_path="evaluation",
            )

            print("\n" + "=" * 60)
            print("MODEL TRAINING SUMMARY")
            print("=" * 60)

            print(f"Model: {args.model}")
            print(f"Training records: {training_rows:,}")
            print(f"Calibration records: {calibration_rows:,}")
            print(f"MAE: {metrics['mae_seconds']:.2f} seconds")
            print(f"RMSE: {metrics['rmse_seconds']:.2f} seconds")

            print(
                "Approximate P95 absolute error: "
                f"{metrics['approximate_p95_absolute_error_seconds']:.2f} seconds"
            )

            print(f"Training and save time: {runtime:.2f} seconds")
            print(f"Model size: {model_path.stat().st_size:,} bytes")
            print(f"Model SHA256: {model_hash}")
            print(f"MLflow run ID: {run.info.run_id}")
            print(f"Evaluation report: {report_path}")
            print("Model training completed successfully.")

    finally:
        connection.close()


if __name__ == "__main__":
    main()
