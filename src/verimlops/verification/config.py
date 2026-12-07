"""Validated configuration for the independent verification engine."""

from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class VerificationConfigModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        validate_default=True,
    )


class FreshnessConfig(VerificationConfigModel):
    maximum_evidence_age_seconds: int = Field(gt=0)


class ServingWindowConfig(VerificationConfigModel):
    duration_seconds: int = Field(gt=0)
    minimum_offered_requests: int = Field(gt=0)
    maximum_error_rate: float = Field(ge=0, le=1)
    maximum_p95_latency_ms: float = Field(gt=0)
    minimum_throughput_ratio: float = Field(gt=0, le=1)
    minimum_distinct_witness_examples: int = Field(gt=0)


class SustainedRecoveryConfig(VerificationConfigModel):
    required_passing_windows: int = Field(ge=2)
    soak_duration_seconds: int = Field(gt=0)
    serving_horizon_seconds: int = Field(gt=0)
    maximum_repair_proposals: int = Field(gt=0)


class RegressionQualityConfig(VerificationConfigModel):
    target: Literal["trip_duration"]
    unit: Literal["seconds"]
    witness_mae_ceiling_seconds: float | None = Field(default=None, gt=0)
    maximum_relative_mae_degradation: float | None = Field(
        default=None,
        ge=0,
        le=1,
    )
    calibration_status: Literal["REQUIRED", "FROZEN"]

    @model_validator(mode="after")
    def require_frozen_thresholds(self) -> Self:
        thresholds = (
            self.witness_mae_ceiling_seconds,
            self.maximum_relative_mae_degradation,
        )
        if self.calibration_status == "FROZEN" and None in thresholds:
            raise ValueError("Frozen quality configuration requires both thresholds")
        if self.calibration_status == "REQUIRED" and any(value is not None for value in thresholds):
            raise ValueError("Uncalibrated quality thresholds must remain null")
        return self


class VerificationConfig(VerificationConfigModel):
    schema_version: Literal["1.0.0"]
    policy_version: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
    freshness: FreshnessConfig
    serving_window: ServingWindowConfig
    sustained_recovery: SustainedRecoveryConfig
    regression_quality: RegressionQualityConfig


def load_verification_config(path: str | Path) -> VerificationConfig:
    config_path = Path(path)
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Verification configuration must be a YAML object")
    return VerificationConfig.model_validate(data)
