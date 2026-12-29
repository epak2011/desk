from datetime import datetime, timedelta, timezone

import public_contract


def _ago(**delta):
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


def _decision(captured_at, trust=None):
    return public_contract.decision_payload({"ticker": "AAPL", "action": "watch", "captured_at": captured_at, "data_trust": trust or {}})["meta"]


def test_old_decision_is_marked_stale_when_read():
    meta = _decision(_ago(days=3))
    assert meta["freshness"] == "stale"
    assert meta["stale"] is True and meta["refresh_required"] is True
    assert _decision(_ago(days=3), {"freshness": "fresh"})["freshness"] == "stale"


def test_recent_decision_is_fresh_and_stored_blocks_remain():
    assert _decision(_ago(hours=2))["freshness"] == "fresh"
    assert _decision(_ago(hours=2), {"freshness": "expired"})["freshness"] == "expired"
    assert _decision(None)["freshness"] == "unknown"


def test_regime_without_a_valid_timestamp_is_not_fresh():
    for stamp in (None, "not-a-date", _ago(hours=-2)):
        meta = public_contract.regime_payload({"generated_at": stamp, "freshness": "fresh"})["meta"]
        assert meta["freshness"] == "unknown"
    assert public_contract.regime_payload({"generated_at": _ago(hours=1), "freshness": "fresh"})["meta"]["freshness"] == "fresh"
    assert public_contract.regime_payload({"generated_at": None, "freshness": "blocked"})["meta"]["freshness"] == "blocked"


def test_future_decision_capture_cannot_report_fresh():
    assert _decision(_ago(hours=-2))["freshness"] == "unknown"
