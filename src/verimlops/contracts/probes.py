"""Independent external probe and partition contracts."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from verimlops.contracts.actions import StateSnapshot
from verimlops.contracts.common import (
    Contract,
    Count,
    Digest,
    Identifier,
    Number,
    PositiveCount,
    Record,
    ResourceRef,
    Timestamp,
)


class DatasetPartition(Contract):
    partition_id: Annotated[str, Field(pattern=r"^part-[0-9a-f]{32}$")]
    role: Literal["training", "calibration", "witness", "audit"]
    manifest_digest: Digest
    starts_at: Timestamp
    ends_at: Timestamp
    row_count: PositiveCount
    target: Literal["trip_duration"]
    unit: Literal["seconds"]

    @model_validator(mode="after")
    def valid_interval(self) -> Self:
        if self.starts_at >= self.ends_at:
            raise ValueError("Partition interval must be nonempty")
        return self


class DatasetManifest(Record):
    record_type: Literal["DatasetManifest"]
    dataset_digest: Digest
    partitions: Annotated[tuple[DatasetPartition, ...], Field(min_length=4, max_length=4)]

    @model_validator(mode="after")
    def isolated_partitions(self) -> Self:
        if {item.role for item in self.partitions} != {
            "training",
            "calibration",
            "witness",
            "audit",
        }:
            raise ValueError("Exactly four partition roles are required")
        ordered = sorted(self.partitions, key=lambda item: item.starts_at)
        if any(
            left.ends_at > right.starts_at
            for left, right in zip(ordered, ordered[1:], strict=False)
        ):
            raise ValueError("Time partitions overlap")
        if [item.role for item in ordered] != ["training", "calibration", "witness", "audit"]:
            raise ValueError("Partitions must be chronological")
        return self


class WitnessPrediction(Contract):
    partition_id: Annotated[str, Field(pattern=r"^part-[0-9a-f]{32}$")]
    partition_role: Literal["witness"]
    example_id: Identifier
    target_seconds: Number
    predicted_seconds: Number | None


class ProbeObservation(Record):
    record_type: Literal["ProbeObservation"]
    request_id: Identifier
    window_id: Identifier
    resource: ResourceRef
    started_at: Timestamp
    finished_at: Timestamp
    latency_ms: Number
    status: Literal["SUCCESS", "ERROR", "TIMEOUT", "MALFORMED"]
    served_state: StateSnapshot | None
    witness: WitnessPrediction | None

    @model_validator(mode="after")
    def coherent_request(self) -> Self:
        if not self.started_at <= self.finished_at <= self.timestamp:
            raise ValueError("Request timestamps are out of order")
        duration_ms = (self.finished_at - self.started_at).total_seconds() * 1000
        if abs(self.latency_ms - duration_ms) > 1.0:
            raise ValueError("Latency does not match timestamps")
        if self.status == "SUCCESS" and self.served_state is None:
            raise ValueError("Successful response needs observed state")
        if self.status != "SUCCESS" and self.witness and self.witness.predicted_seconds is not None:
            raise ValueError("Failed response cannot include a successful prediction")
        return self


class ProbeWindow(Record):
    record_type: Literal["ProbeWindow"]
    window_id: Identifier
    resource: ResourceRef
    starts_at: Timestamp
    ends_at: Timestamp
    offered_requests: Count
    offered_rate_rps: Number
    witness_partition: DatasetPartition
    expected_state: StateSnapshot
    observations: Annotated[tuple[ProbeObservation, ...], Field(max_length=10000)]

    @model_validator(mode="after")
    def valid_window(self) -> Self:
        if not self.starts_at < self.ends_at <= self.timestamp:
            raise ValueError("Window timestamps are out of order")
        if self.witness_partition.role != "witness":
            raise ValueError("Online probes may use only the witness partition")
        ids = [item.request_id for item in self.observations]
        if len(ids) != len(set(ids)) or len(ids) > self.offered_requests:
            raise ValueError("Duplicate or excess observations")
        for item in self.observations:
            if item.window_id != self.window_id or item.resource != self.resource:
                raise ValueError("Observation belongs to another window/resource")
            if not self.starts_at <= item.started_at <= item.finished_at <= self.ends_at:
                raise ValueError("Observation falls outside window")
        return self
