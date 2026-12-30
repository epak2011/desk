import copy

import pandas as pd
import pytest

import forward_paper
import nominal_paper_accounting as nominal

DAYS = pd.to_datetime(["2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12"])


def provider(close, splits=(0, 0, 0, 0), dividends=(0, 0, 0, 0)):
    close = pd.Series(close, index=DAYS, dtype=float)
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Adj Close": close,
                         "Volume": 1000.0, "Dividends": dividends, "Stock Splits": splits}, index=DAYS)


def spec():
    return {"protocol_id": "new", "universe": ["DEMO"], "cost_bps_per_side": 0,
            "starts_on": "2026-11-09", "accounting_version": nominal.VERSION}


def histories(demo):
    flat = provider([100, 100, 100, 100])
    return {"DEMO": demo, "SPY": flat, "QQQ": flat, "SGOV": flat}


def test_catch_up_across_split_counts_split_once():
    # Yahoo reports the pre-split 100 as 50 once the 2-for-1 split has happened.
    demo = provider([50, 50, 50, 50], splits=(0, 0, 2, 0))
    signals = {"2026-11-09": {"DEMO": {"action": "enter_now", "stop": 90.0,
                                        "observed_at": "2026-11-09T23:00:00+00:00"}}}
    days = nominal.catch_up(spec(), histories(demo), signals, [], recorded_at="2026-11-12T23:00:00+00:00")
    held, after = days[1]["wallets"]["DEMO"], days[2]["wallets"]["DEMO"]
    assert held["shares"] == pytest.approx(0.01)
    assert after["shares"] == pytest.approx(0.02)
    assert after["stop"] == pytest.approx(45.0)
    assert after["equity"] == pytest.approx(1.0)
    assert days[-1]["equity"]["same_universe"] == pytest.approx(1.0)
    assert days[1]["raw_bars"]["DEMO"]["Close"] == pytest.approx(100.0)
    assert all(day["accounting_version"] == nominal.VERSION for day in days)


def test_catch_up_matches_daily_recording():
    before = provider([100, 100, 100, 100]).iloc[:2]
    after = provider([50, 50, 50, 50], splits=(0, 0, 2, 0), dividends=(0, 0.5, 0, 0))
    before = before.assign(Dividends=[0, 1.0])
    signals = {"2026-11-09": {"DEMO": {"action": "enter_now", "stop": 90.0,
                                        "observed_at": "2026-11-09T23:00:00+00:00"}}}
    early = {k: v.iloc[:2] for k, v in histories(before).items()}
    first = nominal.catch_up(spec(), early, signals, [], recorded_at="t1")
    rest = nominal.catch_up(spec(), histories(after), signals, first, recorded_at="t2")
    once = nominal.catch_up(spec(), histories(after), signals, [], recorded_at="t2")
    assert rest[-1]["wallets"]["DEMO"] == pytest.approx(once[-1]["wallets"]["DEMO"])
    assert once[1]["raw_bars"]["DEMO"]["Dividends"] == pytest.approx(1.0)
    assert once[-1]["wallets"]["DEMO"]["equity"] == pytest.approx(1.0)


def test_cash_proxy_split_is_neutral():
    data = histories(provider([10, 10, 10, 10]))
    data["SGOV"] = provider([50, 50, 50, 50], splits=(0, 2, 0, 0))
    days = nominal.catch_up(spec(), data, {}, [], recorded_at="t")
    assert days[-1]["equity"]["cash"] == pytest.approx(1.0)


def test_split_after_cutoff_still_restores_nominal_prices():
    demo = provider([50, 50, 50, 50], splits=(0, 0, 0, 2))
    days = nominal.catch_up(spec(), histories(demo), {}, [], recorded_at="t", through="2026-11-11")
    assert [d["session"] for d in days] == ["2026-11-09", "2026-11-10", "2026-11-11"]
    assert days[-1]["raw_bars"]["DEMO"]["Close"] == pytest.approx(100.0)


def test_legacy_ledger_is_never_relabeled():
    legacy = [{"session": "2026-11-09", "wallets": {}}]
    original = copy.deepcopy(legacy)
    with pytest.raises(ValueError, match="accounting"):
        nominal.catch_up(spec(), histories(provider([1, 1, 1, 1])), {}, legacy, recorded_at="t")
    assert legacy == original
    with pytest.raises(ValueError, match="accounting"):
        nominal.catch_up({**spec(), "accounting_version": None}, histories(provider([1, 1, 1, 1])), {}, [], recorded_at="t")


def test_protocol_draft_is_separate_from_frozen_protocol():
    import json
    from pathlib import Path
    root = Path(nominal.__file__).parent
    frozen = json.loads((root / "research/forward-paper-110-v4.json").read_text())
    draft = nominal.draft_protocol(frozen, root, registered_at="2026-12-29T22:00:00+00:00", starts_on="2026-12-30")
    forward_paper.verify(draft, root)
    nominal.verify(draft, root)
    assert draft["protocol_id"] != frozen["protocol_id"]
    assert draft["prior_protocol_preserved"] == frozen["protocol_id"]
    with pytest.raises(ValueError):
        nominal.verify(frozen, root)
    assert nominal.summary(draft, [])["accounting_version"] == nominal.VERSION


def test_frozen_accounting_double_counts_the_same_history():
    demo = provider([50, 50, 50, 50], splits=(0, 0, 2, 0))
    wallet = forward_paper.wallet()
    for i, (day, row) in enumerate(demo.iterrows()):
        bar = {k: float(row[k]) for k in nominal.BAR_FIELDS}
        wallet = forward_paper.advance(wallet, bar, None, session=str(day.date()), cost_bps=0,
                                       passive=True, initial=i == 0)
    assert wallet["equity"] == pytest.approx(2.0)


def test_captured_levels_use_nominal_units(monkeypatch):
    import importlib.util
    from pathlib import Path
    path = Path(nominal.__file__).parent / "scripts/run_nominal_forward_paper.py"
    loader = importlib.util.spec_from_file_location("run_nominal_forward_paper", path)
    runner = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(runner)
    index = pd.bdate_range("2025-01-01", periods=210)
    frame = pd.DataFrame({k: 50.0 for k in ("Open", "High", "Low", "Close", "Adj Close")}, index=index)
    frame = frame.assign(Volume=1000.0, Dividends=0.0, **{"Stock Splits": 0.0})
    frame.iloc[-1, frame.columns.get_loc("Stock Splits")] = 2.0
    monkeypatch.setattr(runner.tactical, "compute", lambda s, b: {"action": "enter_now", "stop": 45.0})
    monkeypatch.setattr(runner.tactical, "apply_extension_execution_overlay", lambda s: s)
    out = runner.capture(spec(), {"DEMO": frame, "SPY": frame}, index[-2], "t")
    assert out["DEMO"]["stop"] == pytest.approx(90.0)


def test_signal_engine_is_explicitly_identified():
    import json
    from pathlib import Path
    root = Path(nominal.__file__).parent
    frozen = json.loads((root / "research/forward-paper-110-v4.json").read_text())
    draft = nominal.draft_protocol(frozen, root, registered_at="2026-12-29T22:00:00+00:00", starts_on="2026-12-30")
    assert draft["signal_engine"] == nominal.SIGNAL_ENGINE
    assert draft["signal_engine"]["current_app_parity"] is False
    report = nominal.summary(draft, [])
    assert report["signal_engine"] == nominal.SIGNAL_ENGINE
    assert report["evidence_label"] == nominal.EVIDENCE_LABEL
    days = nominal.catch_up(spec(), histories(provider([1, 1, 1, 1])), {}, [], recorded_at="t")
    assert days[0]["signal_engine_id"] == nominal.SIGNAL_ENGINE["id"]
    unlabeled = {k: v for k, v in draft.items() if k != "signal_engine"}
    unlabeled["protocol_id"] = forward_paper.identity(unlabeled)
    with pytest.raises(ValueError, match="signal engine"):
        nominal.verify(unlabeled, root)
