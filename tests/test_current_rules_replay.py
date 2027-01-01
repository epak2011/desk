from unittest import mock
import pandas as pd
import pytest
import current_rules_replay as replay
import live_rules
import worker
from test_date_aligned_rs import frame


@pytest.mark.parametrize("bars", [120, 199, 200, 249, 250, 400])
@pytest.mark.parametrize("path", ["refresh_market_snapshot", "_fresh_tactical_state"])
def test_worker_and_replay_have_identical_calls(bars, path):
    dates = pd.bdate_range(end="2026-11-04", periods=500)
    stock, bench = frame(dates[-bars:], .002, .03), frame(dates, .0005, .02)
    expected = replay.compute(stock, bench)
    with mock.patch.object(worker, "_download_history", return_value=stock), \
         mock.patch.object(worker, "_download_benchmark", return_value=bench), \
         mock.patch.object(worker, "_quote_meta", return_value={}), \
         mock.patch.object(worker, "_capture_entry_event", return_value=({}, {})), \
         mock.patch.object(worker, "auto_log_rule_decision", return_value=False), \
         mock.patch.object(worker.backend, "read_json_table", return_value={}), \
         mock.patch.object(worker.backend, "upsert_json_table") as write:
        getattr(worker, path)("DEMO")
    actual = next(c.args[3] for c in write.call_args_list if c.args[0] == "rule_outputs")
    for key in ("action", "price", "entry", "stop", "t1", "t2", "entry_size", "trigger", "setup_score", "rs", "rs_delta", "history"):
        assert actual.get(key) == expected.get(key), key
    assert actual["decision_receipt"]["engine_version"] == live_rules.VERSION


def test_replay_truncates_future_benchmark_and_matches_two_year_worker_window():
    dates = pd.bdate_range("2022-01-03", "2026-11-04")
    stock, bench = frame(dates, .002, .03), frame(dates, .0005, .02)
    cutoff = pd.Timestamp("2025-07-31")
    known = stock.loc[:cutoff]
    expected = live_rules.compute(known.loc[cutoff-pd.DateOffset(years=2):], bench.loc[cutoff-pd.DateOffset(years=2):cutoff])
    changed = bench.copy(); changed.loc[changed.index > cutoff,"Close"] *= 10
    assert replay.compute(known,changed) == expected


def test_report_is_explicitly_versioned_and_freezes_current_pipeline(monkeypatch):
    import backtest_runner
    monkeypatch.setattr(backtest_runner,"replay",lambda *a,**k:{"frozen_sources":{},"code_sha256":{},"strategy_manifests":{"original":{"label":"Original","strategy_id":"old"}}})
    report = replay.replay({},None)
    assert report["replay_id"] == replay.REPLAY_ID
    assert set(replay.SOURCES) <= set(report["code_sha256"])
    assert report["strategy_manifests"]["original"]["strategy_id"] != "old"
    assert "not exact historical app execution" in report["app_parity"]["execution"]


def test_crypto_and_spy_use_their_own_calendar_dates_not_absolute_midnight():
    stock_dates = pd.date_range(end="2026-11-04",periods=400,tz="UTC")
    bench_dates = pd.bdate_range(end="2026-11-04",periods=350,tz="America/New_York")
    stock,bench=frame(stock_dates,.002,.03),frame(bench_dates,.0005,.02)
    assert replay.compute(stock,bench) == live_rules.compute(stock,bench)
