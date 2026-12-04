import os

from datetime import datetime
from fastapi import FastAPI
from pydantic import BaseModel, Field, field_validator
from telemetry import configure_telemetry

app = FastAPI(title="VeriMLOps Feature Service")

configure_telemetry(app, "taxi-features")


class TaxiRequest(BaseModel):
    pickup_datetime: datetime
    pickup_location_id: int = Field(ge=1, le=265)

    @field_validator("pickup_datetime")
    @classmethod
    def local_timestamp(cls, value):
        if value.tzinfo is not None:
            raise ValueError(
                "Provide NYC local wall-clock time without offset"
            )
        return value


@app.get("/health/live")
def live():
    return {"status": "alive"}


@app.get("/health/ready")
def ready():
    return {"status": "ready"}


@app.post("/features")
def transform(request: TaxiRequest):
    pickup = request.pickup_datetime

    features = {
        "pickup_hour": pickup.hour,
        "pickup_day_of_week": pickup.isoweekday(),
        "pickup_month": pickup.month,
        "pickup_location_id": request.pickup_location_id,
        "is_weekend": int(pickup.isoweekday() >= 6),
    }


    fault_mode = os.getenv("FEATURE_FAULT_MODE", "none")

    if fault_mode == "incorrect_hour":
        features["pickup_hour"] = (pickup.hour + 12) % 24

    elif fault_mode == "invalid_schema":
        features.pop("pickup_location_id")

    return features
