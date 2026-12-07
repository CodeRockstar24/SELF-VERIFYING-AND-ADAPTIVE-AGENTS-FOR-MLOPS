
import os
from datetime import datetime
from uuid import uuid4

import httpx

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from telemetry import configure_telemetry

app = FastAPI(title="VeriMLOps Taxi API")

configure_telemetry(app, "taxi-api")

FEATURE_URL = os.getenv(
    "FEATURE_URL",
    "http://taxi-features:8000",
)

INFERENCE_URL = os.getenv(
    "INFERENCE_URL",
    "http://taxi-inference:8000",
)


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
async def ready():
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            for url in (FEATURE_URL, INFERENCE_URL):
                response = await client.get(
                    f"{url}/health/ready"
                )
                response.raise_for_status()

        return {"status": "ready"}

    except httpx.HTTPError:
        raise HTTPException(
            status_code=503,
            detail="Dependency unavailable",
        )


@app.get("/version")
async def version():
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            response = await client.get(
                f"{INFERENCE_URL}/version"
            )
            response.raise_for_status()
            return response.json()

    except httpx.HTTPError:
        raise HTTPException(
            status_code=503,
            detail="Inference unavailable",
        )


@app.post("/predict")
async def predict(
    request: TaxiRequest,
    request_context: Request,
):
    request_id = request_context.headers.get(
        "X-Request-ID"
    ) or str(uuid4())

    headers = {"X-Request-ID": request_id}

    try:
        async with httpx.AsyncClient(timeout=3.0) as client:

            features = await client.post(
                f"{FEATURE_URL}/features",
                json=request.model_dump(mode="json"),
                headers=headers,
            )
            features.raise_for_status()

            prediction = await client.post(
                f"{INFERENCE_URL}/predict",
                json=features.json(),
                headers=headers,
            )
            prediction.raise_for_status()

        return {
            "request_id": request_id,
            **prediction.json(),
        }

    except httpx.TimeoutException:
        raise HTTPException(
            status_code=504,
            detail="Prediction dependency timed out",
        )

    except httpx.HTTPError:
        raise HTTPException(
            status_code=502,
            detail="Prediction dependency failed",
        )
