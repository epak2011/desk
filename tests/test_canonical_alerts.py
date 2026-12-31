from datetime import datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

import pytest

import api_repository
import canonical_alerts
import worker

ET = ZoneInfo("America/New_York")


def et(text):
    return datetime.fromisoformat(text).replace(tzinfo=ET)


def bar(stamp, ticker="DEMO"):
    when = canonical_alerts.timestamp(stamp)
    day = None
    if when is not None:
        day = (when.astimezone(timezone.utc).date() if ticker.endswith("-USD")
               else canonical_alerts._expected_session(when)).isoformat()
    return {"date": day, "retrieved_at": stamp}


def inputs(stamp, market_stamp=None, ticker="DEMO"):
    receipt = {"action": "enter_now", "price": 100, "captured_at": stamp, "invalidation": {"price": 90},
               "source_bar": bar(stamp, ticker)}
    return ({ticker: {"decision_receipt": receipt}},
            {ticker: {"price": 100, "source_bar": bar(stamp if market_stamp is None else market_stamp, ticker)}})


def kinds(rules, markets, now, ticker="DEMO"):
    return {e["kind"] for e in api_repository._attention_events([ticker], rules=rules, markets=markets,
                                                                 holdings={}, now=now)}


@pytest.mark.parametrize("stamp, now, fresh", [
    ("2026-12-29T10:50", "2026-12-29T11:00", True),    # open, recent
    ("2026-12-29T10:00", "2026-12-29T11:00", False),   # open, an hour old
    ("2026-12-28T16:10", "2026-12-29T08:00", True),    # pre-market after prior close
    ("2026-12-18T16:05", "2026-12-21T08:30", True),    # Monday before open, Friday close
    ("2026-12-17T16:05", "2026-12-21T08:30", False),   # Monday before open, Thursday close
    ("2026-12-18T16:05", "2026-12-21T10:30", False),   # Monday open, Friday close
    ("2026-12-18T16:05", "2026-12-19T12:00", True),    # Saturday
    ("2026-12-18T12:00", "2026-12-20T12:00", False),   # Sunday, midday Friday data
    ("2026-12-24T13:05", "2026-12-25T11:00", True),    # Christmas holiday after early close
    ("2026-12-24T13:05", "2026-12-28T09:00", True),    # Monday after Christmas
    ("2026-12-23T16:05", "2026-12-25T11:00", False),   # holiday with an older session
    ("2026-11-25T16:05", "2026-11-26T12:00", True),    # Thanksgiving
    ("2026-11-27T13:05", "2026-11-27T15:00", True),    # after an early close
])
def test_session_aware_policy(stamp, now, fresh):
    rules, markets = inputs(et(stamp).isoformat())
    assert ("trigger_fired" in kinds(rules, markets, et(now))) is fresh


def test_crypto_uses_continuous_age():
    now = et("2026-12-19T12:00")
    rules, markets = inputs((now - timedelta(minutes=45)).isoformat(), ticker="BTC-USD")
    assert "trigger_fired" in kinds(rules, markets, now, "BTC-USD")
    rules, markets = inputs((now - timedelta(minutes=90)).isoformat(), ticker="BTC-USD")
    assert "trigger_fired" not in kinds(rules, markets, now, "BTC-USD")


@pytest.mark.parametrize("stamp", [None, "", "yesterday", "2026-12-29T10:59", "2026-12-29T11:05:00-05:00"])
def test_missing_invalid_or_future_timestamps_are_not_current(stamp):
    now = et("2026-12-29T11:00")
    rules, markets = inputs(stamp)
    rules["DEMO"]["decision_receipt"]["change_summary"] = ["Action changed from watch to enter now."]
    assert kinds(rules, markets, now) == set()


def test_stale_or_missing_market_price_time_blocks_price_alerts():
    now = et("2026-12-29T11:00")
    rules, markets = inputs(now.isoformat(), market_stamp=(now - timedelta(hours=2)).isoformat())
    assert "trigger_fired" not in kinds(rules, markets, now)
    del markets["DEMO"]["source_bar"]
    markets["DEMO"]["updated_at"] = now.isoformat()  # storage time filled in by the reader
    assert "trigger_fired" not in kinds(rules, markets, now)


def test_policy_is_versioned():
    result = canonical_alerts.freshness("DEMO", et("2026-12-29T10:59").isoformat(), now=et("2026-12-29T11:00"))
    assert result["policy"] == canonical_alerts.POLICY_VERSION and result["fresh"]


ENV = {"NOTIFICATIONS_ENABLED": "true", "RESEND_API_KEY": "key", "NOTIFICATION_FROM_EMAIL": "desk@example.com",
       "UNSUBSCRIBE_SECRET": "secret", "APP_BASE_URL": "https://desk.example.com", "DIGEST_SEND_HOUR_ET": "17"}


def digest(rules, markets, now):
    user = {"user_id": "00000000-0000-0000-0000-000000000001", "state": {
        "watchlist": ["DEMO"], "holdings": {},
        "notification_preferences": {"email": "user@example.com", "daily_digest": True, "delivery_enabled": True},
        "ticker_snapshots": {"DEMO": {"market": {"last": 50, "action": "enter_now", "stop": 60}}},
    }}
    tables = {"rule_outputs": rules, "market_snapshots": markets}
    with mock.patch.dict("os.environ", ENV), \
            mock.patch.object(worker.backend, "notification_users", return_value=[user]), \
            mock.patch.object(worker.backend, "read_engine_review_status", return_value={}), \
            mock.patch.object(worker.backend, "read_json_table_many", side_effect=lambda table, keys: tables[table]), \
            mock.patch.object(worker.backend, "enqueue_notification", return_value="row") as enqueue, \
            mock.patch.object(worker.notification_engine, "build_digest",
                              wraps=worker.notification_engine.build_digest) as build:
        worker.queue_daily_user_digests(now=now.astimezone(timezone.utc))
    return build.call_args.args[1], enqueue


def test_digest_matches_api_alerts():
    now = et("2026-12-29T17:30")
    rules, markets = inputs(et("2026-12-29T16:10").isoformat())
    events, enqueue = digest(rules, markets, now)
    api = api_repository._attention_events(["DEMO"], rules=rules, markets=markets, holdings={}, now=now)
    assert [e["id"] for e in events] == [e["id"] for e in api]
    assert enqueue.called


def test_digest_ignores_legacy_snapshots_and_stale_decisions():
    now = et("2026-12-29T17:30")
    rules, markets = inputs(et("2026-12-28T16:10").isoformat())
    events, enqueue = digest(rules, markets, now)
    assert events == [] and not enqueue.called
    events, enqueue = digest({}, {}, now)
    assert events == [] and not enqueue.called


def test_api_image_ships_alert_dependencies():
    from pathlib import Path
    root = Path(canonical_alerts.__file__).parent
    docker = (root / "Dockerfile.api").read_text()
    for name in ("canonical_alerts.py", "attention_engine.py", "market_freshness.py"):
        assert name in docker
    assert "exchange-calendars" in (root / "requirements-api.txt").read_text()


def test_receipt_only_price_requires_source_provenance():
    now = et("2026-12-29T11:00")
    rules, _ = inputs(now.isoformat())
    assert "trigger_fired" in kinds(rules, {}, now)
    receipt = rules["DEMO"]["decision_receipt"]
    receipt["source_bar"] = bar((now - timedelta(hours=3)).isoformat())
    assert "trigger_fired" not in kinds(rules, {}, now)
    receipt["source_bar"] = {"date": "2026-12-28", "retrieved_at": now.isoformat()}
    assert "trigger_fired" not in kinds(rules, {}, now)
    del receipt["source_bar"]
    receipt["input_snapshot"] = {"source_as_of": None}
    assert "trigger_fired" not in kinds(rules, {}, now)
    assert canonical_alerts.needs_collection(["DEMO"], rules=rules, markets={}) == {
        "DEMO": ["decision_receipt.source_bar.date"]}
    receipt["input_snapshot"] = {"source_as_of": now.isoformat()}
    assert "trigger_fired" in kinds(rules, {}, now)


@pytest.mark.parametrize("ticker, day, now, fresh", [
    ("DEMO", "2026-12-29", "2026-12-29T11:00", True),
    ("DEMO", "2026-12-28", "2026-12-29T11:00", False),
    ("DEMO", "2026-12-30", "2026-12-29T11:00", False),
    ("DEMO", "2026-12-18", "2026-12-21T08:30", True),
    ("DEMO", "2026-12-21", "2026-12-21T08:30", False),
    ("DEMO", "2026-12-24", "2026-12-25T11:00", True),
    ("DEMO", "2026-12-23", "2026-12-25T11:00", False),
    ("DEMO", "2026-11-27", "2026-11-27T15:00", True),
    ("BTC-USD", "2026-12-30", "2026-12-29T20:00", True),
    ("BTC-USD", "2026-12-29", "2026-12-29T20:00", False),
])
def test_bar_session_policy(ticker, day, now, fresh):
    when = et(now)
    assert canonical_alerts.source_freshness(ticker, day, when.isoformat(), now=when)["fresh"] is fresh


def test_old_saved_rows_are_recorded_for_collection():
    now = et("2026-12-29T17:30")
    rules = {"DEMO": {"decision_receipt": {"action": "enter_now", "price": 100, "captured_at": now.isoformat()}}}
    markets = {"DEMO": {"price": 100, "updated_at": now.isoformat()}}
    assert canonical_alerts.needs_collection(["DEMO"], rules=rules, markets=markets) == {
        "DEMO": ["decision_receipt.source_bar.date", "market_snapshots.source_bar.date"]}
    events, enqueue = digest(rules, markets, now)
    assert events == [] and not enqueue.called


def download_and_refresh(refresh, last_day):
    import numpy as np
    import pandas as pd
    index = pd.bdate_range(end=last_day, periods=300)
    close = 100 * 1.002 ** np.arange(300)
    frame = pd.DataFrame({"Open": close, "High": close * 1.02, "Low": close * 0.98, "Close": close,
                          "Volume": 1e6}, index=index)

    def download(ticker, **kwargs):
        out = frame.copy()
        out.columns = pd.MultiIndex.from_product([out.columns, [ticker]])
        return out

    with mock.patch.object(worker.yf, "download", side_effect=download), \
            mock.patch.object(worker.tactical, "compute", side_effect=lambda *a: {
                "action": "enter_now", "price": 100, "ma50": 95, "ma200": 90, "stop": 90}), \
            mock.patch.object(worker.tactical, "apply_extension_execution_overlay", side_effect=lambda s: s), \
            mock.patch.object(worker, "_quote_meta", return_value={}), \
            mock.patch.object(worker, "_capture_entry_event", return_value=({}, {})), \
            mock.patch.object(worker, "auto_log_rule_decision", return_value=False), \
            mock.patch.object(worker.backend, "read_json_table", return_value={}), \
            mock.patch.object(worker.backend, "upsert_json_table") as upsert:
        getattr(worker, refresh)("DEMO")
    import json
    saved = {c.args[0]: {"DEMO": json.loads(worker.backend.json_dumps(c.args[3]))} for c in upsert.call_args_list}
    return saved["rule_outputs"], saved["market_snapshots"]


@pytest.mark.parametrize("refresh", ["refresh_market_snapshot", "_fresh_tactical_state"])
def test_stale_downloaded_history_stays_stale_end_to_end(refresh):
    expected = canonical_alerts._expected_session(datetime.now(timezone.utc))
    old = expected - timedelta(days=30)
    rules, markets = download_and_refresh(refresh, old)
    receipt = rules["DEMO"]["decision_receipt"]
    assert receipt["source_bar"] == markets["DEMO"]["source_bar"]
    assert canonical_alerts.bar_date(receipt["source_bar"]["date"]) <= old
    assert receipt["input_snapshot"]["source_as_of"] is None
    now = datetime.now(timezone.utc)
    assert "trigger_fired" not in kinds(rules, markets, now)
    assert "trigger_fired" not in kinds(rules, {}, now)

    rules, markets = download_and_refresh(refresh, expected)
    assert rules["DEMO"]["decision_receipt"]["source_bar"]["date"] == expected.isoformat()
    now = datetime.now(timezone.utc)
    assert "trigger_fired" in kinds(rules, markets, now)
    assert "trigger_fired" in kinds(rules, {}, now)


def test_missing_bar_label_is_not_replaced():
    import pandas as pd
    assert worker._bar_date(5) is None and worker._bar_date(pd.NaT) is None


def test_every_present_provenance_field_must_pass():
    now = et("2026-12-29T11:00")
    rules, _ = inputs(now.isoformat())
    receipt = rules["DEMO"]["decision_receipt"]
    receipt["input_snapshot"] = {"source_as_of": (now - timedelta(hours=3)).isoformat()}
    assert "trigger_fired" not in kinds(rules, {}, now)
    receipt["input_snapshot"] = {}
    receipt["source_bar"] = {"date": now.isoformat(), "retrieved_at": now.isoformat()}
    assert "trigger_fired" not in kinds(rules, {}, now)


@pytest.mark.parametrize("flags, order", [
    (["--maintenance", "--drain"], ["job", "digest", "deliver"]),
    (["--maintenance", "--once"], ["digest", "deliver", "job"]),
])
def test_scheduled_digest_follows_market_scan(monkeypatch, flags, order):
    calls = []
    monkeypatch.setattr("sys.argv", ["worker.py", *flags])
    monkeypatch.setattr(worker, "_api_key", lambda: "")
    monkeypatch.setattr(worker.backend, "has_database", lambda: True)
    for name in ("ensure_backend_schema", "recover_stale_running_jobs", "retire_job_type"):
        monkeypatch.setattr(worker.backend, name, lambda **kwargs: 0)
    for name in ("queue_scheduled_backend_maintenance", "queue_stale_watchlist_market_scan",
                 "queue_stale_research_refresh", "score_due_rule_outcomes"):
        monkeypatch.setattr(worker, name, lambda **kwargs: {})
    monkeypatch.setattr(worker, "run_once", lambda **kwargs: calls.append("job") or (False, True))
    monkeypatch.setattr(worker, "queue_daily_user_digests", lambda: calls.append("digest") or {})
    monkeypatch.setattr(worker, "drain_notification_outbox", lambda **kwargs: calls.append("deliver") or {})
    assert worker.main() == 0
    assert calls == order
