"""Shared versioned wire types. IDs are opaque; digests identify immutable content."""

import hashlib
import json
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")]
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
Code = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]{0,79}$")]
Text = Annotated[str, Field(min_length=1, max_length=2000)]
Number = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Probability = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0)]
PositiveCount = Annotated[int, Field(gt=0)]
Timestamp = AwareDatetime
Arm = Literal["B0", "B1", "B2", "B3", "B4", "A1", "A2", "A3", "TRACK_A"]
SCHEMA_VERSION = "1.0.0"
MAX_WIRE_BYTES = 8 * 1024 * 1024


class Contract(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        revalidate_instances="always",
        validate_default=True,
        allow_inf_nan=False,
        hide_input_in_errors=True,
    )


class EpisodeContext(Contract):
    incident_id: Identifier
    scenario_id: Identifier
    experiment_arm: Arm
    workload_seed: Count


class Record(Contract):
    schema_version: Literal["1.0.0"]
    record_id: Identifier
    context: EpisodeContext
    timestamp: Timestamp
    source: Identifier
    synthetic: bool

    @model_validator(mode="after")
    def consistent_nested_records(self) -> Self:
        for name in type(self).model_fields:
            value = getattr(self, name)
            children = value if isinstance(value, tuple) else (value,)
            for child in children:
                if isinstance(child, Record):
                    if child.context != self.context or child.synthetic != self.synthetic:
                        raise ValueError("Nested record context/provenance mismatch")
                    if child.timestamp > self.timestamp:
                        raise ValueError("Nested record cannot come from the future")
        return self


class ResourceRef(Contract):
    namespace: Annotated[str, Field(pattern=r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")]
    kind: Literal["Deployment"]
    name: Annotated[str, Field(pattern=r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")]


class StateIdentity(Contract):
    image_digest: Digest
    model_digest: Digest
    feature_schema_digest: Digest
    configuration_digest: Digest


def fingerprint(record: Contract) -> str:
    """Hash canonical JSON, including identity, provenance, and action parameters."""
    canonical = json.dumps(
        record.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object key")
        result[key] = value
    return result


def _constant(value: str) -> object:
    raise ValueError("Non-standard JSON numeric constant")


def decode[T: Contract](model: type[T], payload: str | bytes) -> T:
    """Public wire boundary: strict JSON, duplicate-key rejection, bounded size."""
    raw = payload.encode("utf-8") if isinstance(payload, str) else payload
    if len(raw) > MAX_WIRE_BYTES:
        raise ValueError("Contract payload exceeds 8 MiB")
    json.loads(raw, object_pairs_hook=_object, parse_constant=_constant)
    return model.model_validate_json(raw)
