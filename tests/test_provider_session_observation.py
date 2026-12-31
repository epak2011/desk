"""Provider-session checks adapted from Codex's fixtures at 5cc090e."""
from datetime import datetime
from unittest import mock

import pandas as pd
import pytest

import canonical_alerts
import public_contract
import worker

STATE = {"action": "enter_now", "price": 100.0, "ma50": 95.0, "ma200": 90.0}


def bar(day, now):
    return {"date": day, "retrieved_at": now.isoformat()}


def receipt(ticker, day, benchmark_day, now):
    with mock.patch.object(worker, "datetime") as clock, \
            mock.patch.object(worker.backend, "read_json_table", return_value={}):
        clock.now.return_value = now
        out = worker._served_decision_receipt(ticker, dict(STATE), bar(day, now), bar(benchmark_day, now))
    out["captured_at"] = now.isoformat()
    return out


@pytest.mark.parametrize("session, now, fresh", [
    ("2026-12-29", "2026-12-29T16:00:00+00:00", True),
    ("2026-12-28", "2026-12-29T16:00:00+00:00", False),
    ("2026-12-18", "2026-12-21T13:00:00+00:00", True),
    ("2026-12-18", "2026-12-21T16:00:00+00:00", False),
    ("2026-12-24", "2026-12-25T16:00:00+00:00", True),
    ("2026-12-30", "2026-12-29T16:00:00+00:00", False),
    (None, "2026-12-29T16:00:00+00:00", False),
])
def test_retrieval_does_not_replace_actual_session(session, now, fresh):
    now = datetime.fromisoformat(now)
    assert canonical_alerts.bar_current("DEMO", bar(session, now), now=now) is fresh
    expected = canonical_alerts._expected_session(now).isoformat()
    assert receipt("DEMO", session, expected, now)["data_trust"]["executable"] is fresh


def test_old_yahoo_bar_recaptured_now_stays_non_executable():
    now = datetime.fromisoformat("2026-12-29T16:00:00+00:00")
    frame = pd.DataFrame({"Close": [100.0, 101.0]}, index=pd.to_datetime(["2026-12-23", "2026-12-24"]))
    market = worker._market_payload("DEMO", frame, STATE, now.isoformat())
    out = receipt("DEMO", market["source_bar"]["date"], "2026-12-29", now)
    assert out["source_bar"]["date"] == "2026-12-24"
    assert out["input_snapshot"]["source_as_of"] is None
    assert out["data_trust"]["executable"] is False
    assert public_contract.decision_payload(out)["executable"] is False
    rows = canonical_alerts.rows(["DEMO"], rules={"DEMO": {"decision_receipt": out}}, markets={"DEMO": market}, now=now)
    assert rows[0]["market_fresh"] is False


def test_current_stock_does_not_make_stale_benchmark_current():
    now = datetime.fromisoformat("2026-12-29T16:00:00+00:00")
    out = receipt("DEMO", "2026-12-29", "2026-12-28", now)
    assert out["benchmark_source_bar"] == bar("2026-12-28", now)
    assert out["data_trust"]["executable"] is False
    assert out["data_trust"]["blocked_reasons"] == ["Benchmark comparison source is not current."]
    assert out["data_trust"]["issues"] == out["data_trust"]["blocked_reasons"]


def test_missing_provenance_is_not_executable():
    with mock.patch.object(worker.backend, "read_json_table", return_value={}):
        trust = worker._served_decision_receipt("DEMO", dict(STATE))["data_trust"]
    assert trust["executable"] is False and len(trust["blocked_reasons"]) == 2


def test_crypto_receipt_checks_benchmark_on_nyse_calendar():
    now = datetime.fromisoformat("2026-12-27T16:00:00+00:00")  # Sunday after Christmas
    out = receipt("BTC-USD", "2026-12-27", "2026-12-24", now)
    assert out["data_trust"]["executable"] is True
    rules = {"BTC-USD": {"decision_receipt": out}}
    assert canonical_alerts.rows(["BTC-USD"], rules=rules, markets={}, now=now)[0]["market_fresh"] is True
    out["benchmark_source_bar"] = bar("2026-12-23", now)
    assert canonical_alerts.rows(["BTC-USD"], rules=rules, markets={}, now=now)[0]["market_fresh"] is False
    assert receipt("BTC-USD", "2026-12-27", "2026-12-27", now)["data_trust"]["executable"] is False


@pytest.mark.parametrize("refresh", ["refresh_market_snapshot", "_fresh_tactical_state"])
def test_worker_paths_record_both_sources(refresh):
    from datetime import timezone
    sessions = canonical_alerts._calendar().sessions
    last = pd.Timestamp(canonical_alerts._expected_session(datetime.now(timezone.utc)))
    days = pd.DatetimeIndex(sessions[sessions <= last][-260:])
    close = pd.Series(range(260), index=days) * 0.1 + 100
    frame = pd.DataFrame({"Open": close, "High": close + 1, "Low": close - 1, "Close": close, "Volume": 1e6})

    def run(bench):
        with mock.patch.object(worker, "_download_history", return_value=frame), \
                mock.patch.object(worker, "_download_benchmark", return_value=bench), \
                mock.patch.object(worker, "_quote_meta", return_value={}), \
                mock.patch.object(worker, "_capture_entry_event", return_value=({}, {})), \
                mock.patch.object(worker, "auto_log_rule_decision", return_value=True) as log, \
                mock.patch.object(worker.backend, "read_json_table", return_value={}), \
                mock.patch.object(worker.backend, "upsert_json_table") as upsert:
            getattr(worker, refresh)("DEMO")
        rule = next(c.args[3] for c in upsert.call_args_list if c.args[0] == "rule_outputs")
        return rule["decision_receipt"], log.called

    out, _ = run(frame)
    assert out["source_bar"]["date"] == out["benchmark_source_bar"]["date"] == last.date().isoformat()
    assert out["data_trust"]["executable"] is True
    out, logged = run(frame.iloc[:-1])
    assert out["benchmark_source_bar"]["date"] == days[-2].date().isoformat()
    assert out["data_trust"]["executable"] is False and not logged
