import math

import numpy as np
import pandas as pd
import pytest

import date_aligned_rs as aligned
import tactical


def frame(index, drift, wobble=0.0):
    steps = np.arange(len(index))
    close = 100 * (1 + drift) ** steps * (1 + wobble * np.sin(steps / 7))
    return pd.DataFrame({"Open": close, "High": close * 1.02, "Low": close * 0.98,
                         "Close": close, "Volume": 1e6}, index=index)


def asof(bench, day):
    return float(bench["Close"].loc[:day].iloc[-1])


def expected_rs(stock, bench):
    start, end = stock.index[-60], stock.index[-1]
    return (stock.Close.iloc[-1] / stock.Close.iloc[-60]) / (asof(bench, end) / asof(bench, start))


def short_history():
    days = pd.bdate_range("2024-01-01", periods=500)
    return frame(days[-260:], 0.002, 0.03), frame(days, 0.0005, 0.02)


def crypto_history():
    days = pd.date_range("2024-01-01", periods=600, freq="D")
    spy = pd.bdate_range("2024-01-01", days[-1])
    return frame(days, 0.003, 0.05), frame(spy, 0.0005, 0.02)


@pytest.mark.parametrize("case", [short_history, crypto_history])
def test_relative_strength_uses_matching_dates(case):
    stock, bench = case()
    state = aligned.compute(stock, bench)
    now = expected_rs(stock, bench)
    before = expected_rs(stock.iloc[:-10], bench)
    assert state["rs"] == pytest.approx(now)
    assert state["rs_delta"] == pytest.approx(now - before)
    assert state["market_regime"] == tactical.market_regime(bench)
    assert state["rs_alignment_version"] == aligned.VERSION


def test_windows_show_mismatch_before_and_match_after():
    stock, bench = short_history()
    legacy = aligned.legacy_windows(stock, bench)["prior"]
    fixed = aligned.windows(stock, bench)["prior"]
    assert legacy["stock_end"] != legacy["benchmark_end"]
    assert fixed["stock_start"] == fixed["benchmark_start"]
    assert fixed["stock_end"] == fixed["benchmark_end"]

    stock, bench = crypto_history()
    legacy = aligned.legacy_windows(stock, bench)["current"]
    fixed = aligned.windows(stock, bench)["current"]
    assert (pd.Timestamp(legacy["stock_start"]) - pd.Timestamp(legacy["benchmark_start"])).days > 20
    for key in ("start", "end"):
        gap = (pd.Timestamp(fixed[f"stock_{key}"]) - pd.Timestamp(fixed[f"benchmark_{key}"])).days
        assert 0 <= gap <= 2


def test_matching_calendars_are_unchanged():
    days = pd.bdate_range("2024-01-01", periods=400)
    stock, bench = frame(days, 0.002, 0.03), frame(days, 0.0005, 0.02)
    legacy, fixed = tactical.compute(stock, bench), aligned.compute(stock, bench)
    for key in ("action", "rs", "rs_delta", "setup_score", "stop", "market_regime"):
        assert fixed[key] == legacy[key]


def test_timezone_aware_crypto_index_aligns_by_date():
    stock, bench = crypto_history()
    aware = stock.copy()
    aware.index = aware.index.tz_localize("UTC")
    assert aligned.compute(aware, bench)["rs"] == pytest.approx(expected_rs(stock, bench))


def test_uncovered_comparison_window_is_refused():
    stock, bench = short_history()
    assert aligned.compute(stock, bench.iloc[-30:]) is None


def test_replay_is_separately_versioned(monkeypatch):
    import backtest_runner
    seen = {}

    def fake(histories, benchmark, *, compute, **kwargs):
        seen["compute"] = compute
        return {"code_sha256": {}, "frozen_sources": {}, "strategy_manifests": {"original": {"strategy_id": "old"}}}

    monkeypatch.setattr(backtest_runner, "replay", fake)
    report = aligned.replay({}, None, start="2025-01-01", end="2025-02-01", validation_start="2025-01-15")
    assert report["rs_alignment_version"] == aligned.VERSION
    assert "date_aligned_rs.py" in report["code_sha256"]
    assert report["strategy_manifests"]["original"]["strategy_id"] != "old"
    stock, bench = short_history()
    assert math.isclose(seen["compute"](stock, bench)["rs_delta"], aligned.compute(stock, bench)["rs_delta"])


@pytest.mark.parametrize("refresh", ["refresh_market_snapshot", "_fresh_tactical_state"])
def test_worker_uses_date_aligned_relative_strength(refresh):
    from unittest import mock
    import worker
    stock, bench = short_history()
    with mock.patch.object(worker, "_download_history", return_value=stock), \
            mock.patch.object(worker, "_download_benchmark", return_value=bench), \
            mock.patch.object(worker, "_quote_meta", return_value={}), \
            mock.patch.object(worker, "_capture_entry_event", return_value=({}, {})), \
            mock.patch.object(worker, "auto_log_rule_decision", return_value=False), \
            mock.patch.object(worker.backend, "read_json_table", return_value={}), \
            mock.patch.object(worker.backend, "upsert_json_table") as upsert:
        getattr(worker, refresh)("DEMO")
    output = next(c.args[3] for c in upsert.call_args_list if c.args[0] == "rule_outputs")
    assert output["rs_alignment_version"] == aligned.VERSION
    assert output["decision_receipt"]["engine_version"] == "rules-2026.12-b"


def test_streamlit_uses_date_aligned_relative_strength():
    from pathlib import Path
    source = (Path(aligned.__file__).parent / "app.py").read_text()
    assert "tactical.compute(" not in source
    assert 'RULE_ENGINE_VERSION = "rules-2026.12-b"' in source


def test_malformed_and_duplicate_benchmark_dates_are_refused():
    stock, bench = short_history()
    duplicate = pd.concat([bench, bench.iloc[-1:]])
    same_day = pd.concat([bench, bench.iloc[-1:].set_axis([bench.index[-1] + pd.Timedelta(hours=3)])])
    malformed = bench.copy()
    malformed.index = list(bench.index[:-1].astype(str)) + ["not-a-date"]
    missing = bench.copy()
    missing.index = list(bench.index[:-1]) + [pd.NaT]
    positional = bench.reset_index(drop=True)
    unsorted = bench.iloc[::-1]
    for bad in (duplicate, same_day, malformed, missing, positional, unsorted):
        assert aligned.compute(stock, bad) is None


def test_empty_or_missing_benchmark_is_refused():
    stock, bench = short_history()
    for bad in (None, bench.iloc[:0], pd.DataFrame()):
        assert aligned.compute(stock, bad) is None
    assert aligned.compute(None, bench) is None


def test_stale_benchmark_is_not_stretched():
    stock, bench = crypto_history()
    assert aligned.compute(stock, bench.loc[:stock.index[-1] - pd.Timedelta(days=30)]) is None
    gap = bench[(bench.index < stock.index[-40]) | (bench.index > stock.index[-20])]
    assert aligned.compute(stock, gap) is None


def test_weekend_crypto_bar_uses_prior_session():
    days = pd.date_range(end="2026-12-27", periods=300, freq="D")  # ends on a Sunday
    stock = frame(days, 0.003, 0.05)
    bench = frame(pd.bdate_range(days[0] - pd.Timedelta(days=10), "2026-12-28"), 0.0005, 0.02)
    window = aligned.windows(stock, bench)["current"]
    assert window["stock_end"] == "2026-12-27" and window["benchmark_end"] == "2026-12-25"
    state = aligned.compute(stock, bench)
    assert state["rs"] == pytest.approx(expected_rs(stock, bench))
    assert state["market_regime"] == tactical.market_regime(bench.loc[:"2026-12-25"])


@pytest.mark.parametrize("case", [short_history, crypto_history])
def test_future_benchmark_data_does_not_change_either_window(case):
    stock, bench = case()
    cut = stock.iloc[:-15]
    known = bench.loc[:cut.index[-1]]
    altered = bench.copy()
    altered.loc[altered.index > cut.index[-1], "Close"] *= 3
    for window in aligned.windows(cut, altered).values():
        assert window["benchmark_start"] <= window["stock_start"]
        assert window["benchmark_end"] <= window["stock_end"]
    a, b = aligned.compute(cut, known), aligned.compute(cut, altered)
    for key in ("rs", "rs_delta", "action", "market_regime"):
        assert a[key] == b[key]
    prior_end = cut.index[-11]
    later = known.copy()
    later.loc[later.index > prior_end, "Close"] *= 2
    prior_rs = lambda s: s["rs"] - s["rs_delta"]
    assert prior_rs(aligned.compute(cut, later)) == pytest.approx(prior_rs(a))


def test_real_replay_has_separate_identity():
    import backtest_runner
    days = pd.bdate_range("2024-01-01", periods=300)
    stock, bench = frame(days[60:], 0.002, 0.03), frame(days, 0.0005, 0.02)
    kwargs = dict(start=stock.index[215], end=stock.index[222], validation_start=stock.index[219])
    legacy = backtest_runner.replay({"DEMO": stock}, bench, **kwargs)
    fixed = aligned.replay({"DEMO": stock}, bench, **kwargs)
    assert fixed["replay_id"] == aligned.REPLAY_ID
    for version, manifest in fixed["strategy_manifests"].items():
        assert manifest["strategy_id"] != legacy["strategy_manifests"][version]["strategy_id"]
        assert manifest["label"] != legacy["strategy_manifests"][version]["label"]


def nyse(end, periods=320):
    import exchange_calendars
    sessions = exchange_calendars.get_calendar("XNYS").sessions
    return pd.DatetimeIndex(sessions[sessions <= pd.Timestamp(end)][-periods:])


def test_duplicate_stock_dates_are_refused():
    stock, bench = short_history()
    assert aligned.compute(pd.concat([stock, stock.iloc[-1:]]), bench) is None


def test_carry_is_limited_to_one_nyse_session():
    days = nyse("2026-12-23")
    stock, bench = frame(days, 0.002, 0.03), frame(days, 0.0005, 0.02)
    assert aligned.compute(stock, bench.iloc[:-1]) is not None
    assert aligned.compute(stock, bench.iloc[:-2]) is None
    assert aligned.compute(stock, bench.drop(days[-20])) is not None
    assert aligned.compute(stock, bench.drop(days[-21:-19])) is None


def test_long_holiday_weekend_costs_no_carry():
    # Good Friday 2026-04-03: Sunday's crypto bar is three days after Thursday's close.
    stock = frame(pd.date_range(end="2026-04-07", periods=300, freq="D"), 0.003, 0.05)
    bench = frame(nyse("2026-04-02"), 0.0005, 0.02)
    assert aligned.windows(stock.loc[:"2026-04-05"], bench)["current"]["benchmark_end"] == "2026-04-02"
    assert aligned.compute(stock.loc[:"2026-04-06"], bench) is not None
    assert aligned.compute(stock, bench) is None


def test_carry_outside_the_published_calendar_counts_weekdays():
    days = pd.bdate_range("1990-01-01", periods=300)
    stock, bench = frame(days, 0.002, 0.03), frame(days, 0.0005, 0.02)
    assert aligned.compute(stock, bench.iloc[:-1]) is not None
    assert aligned.compute(stock, bench.iloc[:-2]) is None
