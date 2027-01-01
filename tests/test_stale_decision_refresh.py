from datetime import datetime, timedelta, timezone
from unittest import mock

import api_repository


def saved(age):
    stamp = (datetime.now(timezone.utc) - age).isoformat()
    return {"decision": {"ticker": "DEMO", "action": "watch", "captured_at": stamp}}


def test_stale_saved_decision_queues_a_refresh():
    with mock.patch.object(api_repository, "decision", return_value=saved(timedelta(days=10))), \
            mock.patch.object(api_repository.backend_layer, "enqueue_job", return_value="job-1") as enqueue:
        result = api_repository.request_decision("DEMO", "user-a")
    assert result["status"] == "queued"
    assert result["poll_url"] == "/v1/analysis-requests/job-1"
    assert enqueue.call_args.kwargs["requested_by"] == "api:user-a"


def test_current_saved_decision_is_returned_immediately():
    with mock.patch.object(api_repository, "decision", return_value=saved(timedelta(minutes=1))), \
            mock.patch.object(api_repository.backend_layer, "enqueue_job") as enqueue:
        result = api_repository.request_decision("DEMO", "user-a")
    assert result["status"] == "ready"
    enqueue.assert_not_called()


def test_api_image_includes_freshness_rules():
    from pathlib import Path
    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile.api").read_text()
    assert "market_freshness.py" in dockerfile


def test_recent_source_blocked_receipt_queues_price_only_refresh():
    import canonical_alerts
    payload = saved(timedelta(minutes=1))
    payload["decision"]["data_trust"] = {
        "executable": False, "blocked_reasons": [canonical_alerts.STALE_PRICE]}
    with mock.patch.object(api_repository, "decision", return_value=payload), \
            mock.patch.object(api_repository.backend_layer, "enqueue_job", return_value="price-retry") as enqueue:
        result = api_repository.request_decision("DEMO", "user-a")
    assert result["status"] == "queued"
    assert enqueue.call_args.args == ("market_snapshot",)
    assert enqueue.call_args.kwargs["ticker"] == "DEMO"


def test_short_history_is_not_automatically_retried_as_a_transport_failure():
    payload = saved(timedelta(minutes=1))
    payload["decision"].update(action="insufficient_history", data_trust={
        "executable": False, "blocked_reasons": ["Required trend history is incomplete."]})
    with mock.patch.object(api_repository, "decision", return_value=payload), \
            mock.patch.object(api_repository.backend_layer, "enqueue_job") as enqueue:
        result = api_repository.request_decision("DEMO", "user-a")
    assert result["status"] == "ready"
    enqueue.assert_not_called()
