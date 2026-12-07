"""Verify the independent probe does not trust a prediction lacking a matching pod UID."""

from datetime import timedelta

import pytest

from verimlops.adapters.verified_live_probes import VerifiedLiveProbeSource
from verimlops.contracts import examples
from verimlops.contracts.probes import DatasetPartition


@pytest.mark.parametrize(
    ("response_uid", "after_uids", "expected_status"),
    [
        ("pod-1", {"pod-1"}, "SUCCESS"),
        ("unknown", {"pod-1"}, "MALFORMED"),
        ("pod-1", {"pod-2"}, "MALFORMED"),
    ],
)
def test_response_state_requires_a_stable_observed_pod(response_uid, after_uids, expected_status):
    expected = examples.state().model_copy(
        update={"synthetic": False, "desired_replicas": 1, "ready_replicas": 1}
    )
    starts = expected.timestamp + timedelta(seconds=1)
    finished = starts + timedelta(milliseconds=25)
    partition = DatasetPartition(
        partition_id="part-" + "a" * 32,
        role="witness",
        manifest_digest=examples.HASHES["evidence"],
        starts_at=starts,
        ends_at=starts + timedelta(days=1),
        row_count=1,
        target="trip_duration",
        unit="seconds",
    )
    report = {
        "before_state": expected.model_dump(mode="json"),
        "gates": {"state_stable": True, "post_execution": True},
    }
    raw = {
        "summary": {
            "window_id": "window-1",
            "started_at": starts.isoformat(),
            "finished_at": finished.isoformat(),
            "offered_requests": 1,
            "offered_rate_rps": 1.0,
        },
        "observations": [
            {
                "request_id": "r-1",
                "example_id": "e-1",
                "status": "SUCCESS",
                "model_digest": expected.identity.model_digest,
                "feature_schema_digest": expected.identity.feature_schema_digest,
                "serving_pod_uid": response_uid,
                "target_seconds": 40.0,
                "predicted_seconds": 46.0,
                "started_at": starts.isoformat(),
                "finished_at": finished.isoformat(),
            }
        ],
    }
    result = VerifiedLiveProbeSource.make_probe_window(
        expected.context,
        expected,
        report,
        raw,
        {"pod-1"},
        after_uids,
        partition,
    )
    assert result.observations[0].status == expected_status
    if expected_status == "MALFORMED":
        assert result.observations[0].served_state is None
        assert result.observations[0].witness.predicted_seconds is None


@pytest.mark.parametrize(("status_code", "attempts"), [(503, 2), (403, 1)])
def test_probe_state_retries_only_transient_http_failures(monkeypatch, status_code, attempts):
    import httpx

    from verimlops.adapters.kubernetes_state import KubernetesState
    from verimlops.adapters.verified_live_probes import StabilizingProbeState

    expected = examples.state()
    request = httpx.Request("GET", "http://127.0.0.1:18000/version")
    calls = []

    def read(self, context):
        calls.append(context)
        if len(calls) == 1:
            response = httpx.Response(status_code, request=request)
            raise httpx.HTTPStatusError("read failed", request=request, response=response)
        return expected

    monkeypatch.setattr(KubernetesState, "snapshot", read)
    monkeypatch.setattr("verimlops.adapters.verified_live_probes.sleep", lambda seconds: None)
    if status_code == 503:
        assert StabilizingProbeState().snapshot(expected.context) == expected
    else:
        with pytest.raises(httpx.HTTPStatusError):
            StabilizingProbeState().snapshot(expected.context)
    assert len(calls) == attempts
