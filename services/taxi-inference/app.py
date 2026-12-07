import time

import hashlib
import json
import math
import os

from pathlib import Path

import lightgbm as lgb
import numpy as np
import xgboost as xgb

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from telemetry import configure_telemetry

app = FastAPI(title="VeriMLOps Inference Service")

configure_telemetry(app, "taxi-inference")

MODEL_DIR = Path("/app/models")

FEATURES = [
    "pickup_hour",
    "pickup_day_of_week",
    "pickup_month",
    "pickup_location_id",
    "is_weekend",
]

MODEL_FILES = {
    "xgboost": "xgboost.json",
    "lightgbm": "lightgbm.txt",
    "baseline": "baseline.json",
}

ACTIVE_MODEL = os.getenv("ACTIVE_MODEL", "xgboost")
SERVING_POD_UID = os.getenv("SERVING_POD_UID")

MODEL_PATH = MODEL_DIR / MODEL_FILES[ACTIVE_MODEL]

MODEL_DIGEST = "sha256:" + hashlib.sha256(
    MODEL_PATH.read_bytes()
).hexdigest()

MANIFEST = json.loads(
    Path("/app/dataset_partitions_2025.json").read_text()
)

SCHEMA_DIGEST = (
    "sha256:" + MANIFEST["feature_schema_sha256"]
)

if ACTIVE_MODEL == "xgboost":
    model = xgb.Booster(params={"nthread": 1})
    model.load_model(str(MODEL_PATH))

elif ACTIVE_MODEL == "lightgbm":
    model = lgb.Booster(model_file=str(MODEL_PATH))

else:
    model = json.loads(MODEL_PATH.read_text())


class FeatureRequest(BaseModel):
    pickup_hour: int = Field(ge=0, le=23)
    pickup_day_of_week: int = Field(ge=1, le=7)
    pickup_month: int = Field(ge=1, le=12)
    pickup_location_id: int = Field(ge=1, le=265)
    is_weekend: int = Field(ge=0, le=1)


@app.get("/health/live")
def live():
    return {"status": "alive"}


@app.get("/health/ready")
def ready():
    return {
        "status": "ready",
        "model": ACTIVE_MODEL,
    }


@app.get("/version")
def version():
    return {
        "model": ACTIVE_MODEL,
        "model_digest": MODEL_DIGEST,
        "feature_schema_digest": SCHEMA_DIGEST,
        "serving_pod_uid": SERVING_POD_UID,
    }


@app.post("/predict")
def predict(request: FeatureRequest):

    delay_ms = int(os.getenv("INFERENCE_DELAY_MS", "0"))

    if not 0 <= delay_ms <= 5000:
        raise ValueError("Invalid inference delay")

    if delay_ms:
        time.sleep(delay_ms / 1000)

    values = request.model_dump()

    X = np.array(
        [[values[name] for name in FEATURES]],
        dtype=np.float32,
    )

    if ACTIVE_MODEL == "xgboost":
        prediction = float(
            model.predict(
                xgb.DMatrix(X, feature_names=FEATURES)
            )[0]
        )

    elif ACTIVE_MODEL == "lightgbm":
        prediction = float(
            model.predict(X, num_threads=1)[0]
        )

    else:
        prediction = float(
            model["mean_duration_seconds"]
        )

    if not math.isfinite(prediction) or prediction <= 0:
        raise HTTPException(
            status_code=500,
            detail="Invalid model prediction",
        )

    return {
        "trip_duration_seconds": prediction,
        **version(),
    }
