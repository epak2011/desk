"""Independent adversarial checks for the frozen audited app replay.

These fixtures use synthetic bars only. They do not download prices, refresh
saved decisions, or run the 504-name study.
"""
import copy
import gzip
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts/audited_app_replay")]

import report
import run as replay
import validation_backtest as adapter
from ledger import advance, new_book, plan, plan_full_technical, receipt


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def state(price=100.0, **kw):
    payload = {
        "action": "enter_now",
        "price": price,
        "stop": price * 0.95,
        "t1": price * 1.2,
        "ma20": price * 0.98,
        "ma50": price * 0.95,
        "ma200": price * 0.90,
        "rsi14": 55.0,
        "setup_score": 8.0,
        "rs": 1.1,
        "entry_size": "starter",
        "history": {"status": "complete"},
        "rs_alignment_version": "date-aligned-rs-v1",
    }
    payload.update(kw)
    return payload


def write_provider(path, index, opens, closes, splits=None, dividends=None):
    opens = np.asarray(opens, dtype=float)
    closes = np.asarray(closes, dtype=float)
    splits = np.zeros(len(index)) if splits is None else np.asarray(splits, dtype=float)
    dividends = np.zeros(len(index)) if dividends is None else np.asarray(dividends, dtype=float)
    pd.DataFrame({
        "Date": index,
        "Open": opens,
        "High": np.maximum(opens, closes) * 1.01,
        "Low": np.minimum(opens, closes) * 0.99,
        "Close": closes,
        "Adj Close": closes,
        "Volume": 1_000_000.0,
        "Dividends": dividends,
        "Stock Splits": splits,
    }).to_csv(path, index=False)


def flat_tree(tmp_path, stock_px=100.0, spy_px=100.0, qqq_px=100.0, end="2021-01-08"):
    data = tmp_path / "data"
    prior = tmp_path / "prior"
    out = tmp_path / "out"
    (data / "provider").mkdir(parents=True)
    (prior / "stocks-app50").mkdir(parents=True)
    (prior / "tapes-app50").mkdir()
    index = pd.bdate_range("2020-01-02", end)
    stock = np.full(len(index), float(stock_px))
    spy = np.full(len(index), float(spy_px))
    qqq = np.full(len(index), float(qqq_px))
    write_provider(data / "provider" / "AAA.csv", index, stock, stock)
    write_provider(data / "provider" / "SPY.csv", index, spy, spy)
    write_provider(tmp_path / "QQQ.csv", index, qqq, qqq)
    (data / "manifest.json").write_text(json.dumps({
        "files": {
            "AAA": {"sha256": sha(data / "provider" / "AAA.csv")},
            "SPY": {"sha256": sha(data / "provider" / "SPY.csv")},
        }
    }))
    return data, prior, out, tmp_path / "QQQ.csv", index


def load_result(out, ticker="AAA"):
    return json.loads(gzip.decompress((Path(out) / "stocks" / f"{ticker}.json.gz").read_bytes()))


def run_worker(data, prior, out, qqq, identity=None):
    identity = identity or {"fixture": "adversarial"}
    return replay.worker(("AAA", str(data), str(prior), str(out), str(qqq), identity))


def enter_native(stock, bench, day):
    price = float(stock.Close.iloc[-1])
    return state(price, stop=price * 0.5, t1=price * 2.0)


def watch_native(stock, bench, day):
    price = float(stock.Close.iloc[-1])
    return state(price, action="watch", entry_size=None)


def write_prior_tape(data, prior, ticker="AAA"):
    nominal, adjusted = adapter.prepare_frame(adapter.load_provider(data / "provider" / f"{ticker}.csv"))
    bench_n, bench_a = adapter.prepare_frame(adapter.load_provider(data / "provider" / "SPY.csv"))
    calendar = bench_n.index
    sample = calendar[(calendar >= replay.START) & (calendar <= replay.END)]
    start = next(
        day for day in sample
        if day in nominal.index and calendar.get_loc(day) > 0 and calendar[calendar.get_loc(day) - 1] in nominal.index
    )
    dates = sample[sample >= start]
    seed = calendar[calendar.get_loc(start) - 1]
    rows = []
    for day in [seed, *list(dates)]:
        cut = day - pd.DateOffset(years=2)
        stock = adapter.historical_prefix(nominal, adjusted, day).loc[cut:]
        bench = adapter.historical_prefix(bench_n, bench_a, day).loc[cut:]
        rows.append((str(day.date()), replay.native(stock, bench, day), len(stock), stock.index.equals(bench.index)))
    tape = prior / "tapes-app50" / f"{ticker}.jsonl.gz"
    with gzip.open(tape, "wt") as handle:
        for stamp, saved, *_ in rows:
            handle.write(json.dumps({"session": stamp, "state": saved}) + "\n")
    report_path = prior / "stocks-app50" / f"{ticker}.json"
    report_path.write_text(json.dumps({
        "status": "included",
        "source_sha256": sha(data / "provider" / f"{ticker}.csv"),
        "identity": {
            "work/trading-desk/tactical.py": sha(ROOT / "tactical.py"),
            "work/trading-desk/decision_contract.py": sha(ROOT / "decision_contract.py"),
        },
        "tape_sha256": sha(tape),
    }))
    return rows, seed, dates


def rewrite_tape(prior, rows, mutator, ticker="AAA"):
    tape = prior / "tapes-app50" / f"{ticker}.jsonl.gz"
    with gzip.open(tape, "wt") as handle:
        for stamp, saved, *_ in rows:
            saved = mutator(stamp, copy.deepcopy(saved))
            handle.write(json.dumps({"session": stamp, "state": saved}) + "\n")
    report_path = prior / "stocks-app50" / f"{ticker}.json"
    payload = json.loads(report_path.read_text())
    payload["tape_sha256"] = sha(tape)
    report_path.write_text(json.dumps(payload))


def test_close_signal_cannot_fill_on_the_same_session():
    book = plan(new_book(), "X", state(), receipt("X", state(), "2021-01-04"), "2021-01-04", "APP_FIXED")[0]
    assert book["shares"] == 0
    assert book["pending"]["decision_close"] == "2021-01-04"
    with pytest.raises(AssertionError):
        advance(book, (100.0, 101.0, 1.0, 0.0), "2021-01-04", 1.0, 1.0)
    filled = advance(book, (102.0, 103.0, 1.0, 0.0), "2021-01-05", 1.0, 1.0)
    assert filled["fills"][0]["execution_open"] == "2021-01-05"
    assert filled["fills"][0]["price"] == 102.0
    assert filled["shares"] == pytest.approx(6250.0 / 102.0)


def test_seed_close_fills_at_the_first_sample_open_not_the_seed_close(tmp_path, monkeypatch):
    data, prior, out, qqq, index = flat_tree(tmp_path)
    stock = pd.read_csv(data / "provider" / "AAA.csv")
    stock.loc[stock.Date == "2021-01-04", ["Open", "High", "Low", "Close", "Adj Close"]] = [100, 111, 99, 110, 110]
    stock.to_csv(data / "provider" / "AAA.csv", index=False)
    manifest = json.loads((data / "manifest.json").read_text())
    manifest["files"]["AAA"]["sha256"] = sha(data / "provider" / "AAA.csv")
    (data / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(replay, "native", enter_native)
    assert run_worker(data, prior, out, qqq)["status"] == "included"
    record = load_result(out)
    seed = str(index[index.get_loc(pd.Timestamp("2021-01-04")) - 1].date())
    first = record["fills"]["APP_FIXED"][0]
    assert first["decision_close"] == seed
    assert first["execution_open"] == "2021-01-04"
    assert first["price"] == 100.0
    assert record["dates"][0] == "2021-01-04"
    assert seed not in record["dates"]
    assert record["curves"]["APP_FIXED"][0] == pytest.approx(record["traces"]["APP_FIXED"][0]["cash"] + record["traces"]["APP_FIXED"][0]["shares"] * 110.0)


def test_app_sizing_uses_numeric_starter_normal_full_and_risk_cap():
    cases = [
        ("starter", 95.0, 6250.0),
        ("normal", 95.0, 12500.0),
        ("full", 95.0, 20000.0),
        ("full", 90.0, 10000.0),
        ("starter", 80.0, 5000.0),
    ]
    for size, stop, dollars in cases:
        payload = state(100.0, entry_size=size, stop=stop)
        book = plan(new_book(), "X", payload, receipt("X", payload, "2021-01-04"), "2021-01-04", "APP_FIXED")[0]
        assert book["pending"]["dollars"] == dollars
        assert book["shares"] == 0
    held = advance(
        plan(new_book(), "X", state(entry_size="starter"), receipt("X", state(entry_size="starter"), "2021-01-04"), "2021-01-04", "APP_FIXED")[0],
        (100.0, 100.0, 1.0, 0.0), "2021-01-05", 1.0, 1.0,
    )
    added, read = plan(held, "X", state(entry_size="full"), receipt("X", state(entry_size="full"), "2021-01-05"), "2021-01-05", "APP_FIXED")
    assert read["action"] == "Hold"
    assert added["pending"]["kind"] == "buy"
    assert added["pending"]["dollars"] == 18750.0
    capped = advance(
        {**added, "pending": {**added["pending"], "dollars": 10000.0}},
        (200.0, 200.0, 1.0, 0.0), "2021-01-06", 1.0, 1.0,
    )
    assert capped["shares"] * 200.0 <= 25000.0 + 1e-6


def test_matched_controls_invest_the_same_sleeve_from_the_same_first_open(tmp_path, monkeypatch):
    data, prior, out, qqq, _ = flat_tree(tmp_path, stock_px=100.0, spy_px=50.0, qqq_px=25.0)
    for path, first_close in (
        (data / "provider" / "AAA.csv", 110.0),
        (data / "provider" / "SPY.csv", 55.0),
        (qqq, 20.0),
    ):
        frame = pd.read_csv(path)
        frame.loc[frame.Date == "2021-01-04", ["Open", "High", "Low", "Close", "Adj Close"]] = [
            frame.loc[frame.Date == "2021-01-04", "Open"].iloc[0],
            max(float(frame.loc[frame.Date == "2021-01-04", "Open"].iloc[0]), first_close) * 1.01,
            min(float(frame.loc[frame.Date == "2021-01-04", "Open"].iloc[0]), first_close) * 0.99,
            first_close,
            first_close,
        ]
        frame.to_csv(path, index=False)
    manifest = json.loads((data / "manifest.json").read_text())
    manifest["files"]["AAA"]["sha256"] = sha(data / "provider" / "AAA.csv")
    manifest["files"]["SPY"]["sha256"] = sha(data / "provider" / "SPY.csv")
    (data / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(replay, "native", watch_native)
    assert run_worker(data, prior, out, qqq)["status"] == "included"
    record = load_result(out)
    assert record["curves"]["HOLD_STOCK_25"][0] == pytest.approx(75000.0 + 25000.0 / 100.0 * 110.0)
    assert record["curves"]["HOLD_SPY_25"][0] == pytest.approx(75000.0 + 25000.0 / 50.0 * 55.0)
    assert record["curves"]["HOLD_QQQ_25"][0] == pytest.approx(75000.0 + 25000.0 / 25.0 * 20.0)
    assert record["curves"]["HOLD_STOCK_100"][0] == pytest.approx(100000.0 / 100.0 * 110.0)
    app = next(row for row in record["rows"] if row["mode"] == "APP_FIXED")
    full = next(row for row in record["rows"] if row["mode"] == "TECHNICAL_FULL")
    assert app["same_stock_final_value"] == record["curves"]["HOLD_STOCK_25"][-1]
    assert app["spy_final_value"] == record["curves"]["HOLD_SPY_25"][-1]
    assert app["qqq_final_value"] == record["curves"]["HOLD_QQQ_25"][-1]
    assert full["same_stock_final_value"] == record["curves"]["HOLD_STOCK_100"][-1]
    assert record["curves"]["APP_FIXED"][-1] == 100000.0


def test_splits_and_dividends_conserve_cash_and_do_not_create_split_profit(tmp_path, monkeypatch):
    data, prior, out, qqq, index = flat_tree(tmp_path, end="2021-01-08")
    stock = pd.read_csv(data / "provider" / "AAA.csv")
    # Yahoo-style split-adjusted tape: a 2-for-1 on 2021-01-06 leaves the CSV price at 50
    # before and after the split, which reconstructs to a contemporaneous price of 100 then 50.
    stock[["Open", "High", "Low", "Close", "Adj Close"]] = [50.0, 50.5, 49.5, 50.0, 50.0]
    stock.loc[stock.Date == "2021-01-06", "Stock Splits"] = 2.0
    stock.loc[stock.Date == "2021-01-05", "Dividends"] = 0.5
    stock.loc[stock.Date == "2021-01-07", "Dividends"] = 1.0
    stock.to_csv(data / "provider" / "AAA.csv", index=False)
    manifest = json.loads((data / "manifest.json").read_text())
    manifest["files"]["AAA"]["sha256"] = sha(data / "provider" / "AAA.csv")
    (data / "manifest.json").write_text(json.dumps(manifest))
    nominal, _ = adapter.prepare_frame(adapter.load_provider(data / "provider" / "AAA.csv"))
    assert float(nominal.loc["2021-01-04", "Open"]) == 100.0
    assert float(nominal.loc["2021-01-05", "Dividends"]) == 1.0
    assert float(nominal.loc["2021-01-06", "Open"]) == 50.0
    monkeypatch.setattr(replay, "native", enter_native)
    assert run_worker(data, prior, out, qqq)["status"] == "included"
    record = load_result(out)
    traces = dict(zip(record["dates"], record["traces"]["APP_FIXED"]))
    assert traces["2021-01-04"]["shares"] == pytest.approx(20.0)
    assert traces["2021-01-04"]["average_entry"] == pytest.approx(100.0)
    assert traces["2021-01-05"]["cash"] == pytest.approx(traces["2021-01-04"]["cash"] - 2000.0 + 20.0 * 1.0)
    assert traces["2021-01-06"]["shares"] == pytest.approx(traces["2021-01-05"]["shares"] * 2.0 + 40.0)
    assert traces["2021-01-06"]["stop"] == pytest.approx(25.0)
    assert traces["2021-01-06"]["average_entry"] == pytest.approx(50.0)
    assert record["curves"]["APP_FIXED"][2] == pytest.approx(100000.0 + 20.0)
    hold = record["curves"]["HOLD_STOCK_25"]
    assert hold[0] == pytest.approx(100000.0)
    assert hold[1] == pytest.approx(100000.0 + 250.0)
    assert hold[2] == pytest.approx(hold[1])
    assert hold[3] == pytest.approx(hold[2] + 500.0)

    bought = advance(
        plan(new_book(), "X", state(), receipt("X", state(), "2021-01-04"), "2021-01-04", "APP_FIXED")[0],
        (100.0, 100.0, 1.0, 1.0), "2021-01-05", 1.0, 1.0,
    )
    assert bought["cash"] == 93750.0
    held = advance(
        plan(new_book(), "X", state(), receipt("X", state(), "2021-01-04"), "2021-01-04", "APP_FIXED")[0],
        (100.0, 100.0, 1.0, 0.0), "2021-01-05", 1.0, 1.0,
    )
    exiting, _ = plan(held, "X", state(90.0), receipt("X", state(90.0), "2021-01-05"), "2021-01-05", "APP_FIXED")
    sold = advance(exiting, (100.0, 100.0, 1.0, 1.0), "2021-01-06", 1.0, 1.0)
    assert sold["shares"] == 0
    assert sold["cash"] == pytest.approx(100062.5)


def test_one_third_trim_happens_once_and_raises_the_stop_to_break_even():
    book = advance(
        plan(new_book(), "X", state(), receipt("X", state(), "2021-01-04"), "2021-01-04", "APP_FIXED")[0],
        (100.0, 100.0, 1.0, 0.0), "2021-01-05", 1.0, 1.0,
    )
    rich = state(125.0, ma20=110.0, rsi14=75.0)
    planned, read = plan(book, "X", rich, receipt("X", rich, "2021-01-05"), "2021-01-05", "APP_FIXED")
    assert read["action"] == "Take profit"
    assert planned["pending"]["kind"] == "trim"
    assert planned["pending"]["fraction"] == pytest.approx(1.0 / 3.0)
    assert planned["shares"] == pytest.approx(62.5)
    filled = advance(planned, (130.0, 125.0, 1.0, 0.0), "2021-01-06", 1.0, 1.0)
    assert filled["fills"][-1]["execution_open"] == "2021-01-06"
    assert filled["shares"] == pytest.approx(62.5 * 2.0 / 3.0)
    assert filled["stop"] == 100.0
    assert filled["trimmed"] is True
    again, _ = plan(filled, "X", rich, receipt("X", rich, "2021-01-06"), "2021-01-06", "APP_FIXED")
    assert again["pending"] is None
    control, control_read = plan(book, "X", rich, receipt("X", rich, "2021-01-05"), "2021-01-05", "UNAMBIGUOUS_CONTROL")
    assert control_read["action"] == "Take profit"
    assert control["pending"] is None


def test_break_even_stop_raise_waits_for_the_next_open_and_cannot_lower_the_stop():
    book = advance(
        plan(new_book(), "X", state(), receipt("X", state(), "2021-01-04"), "2021-01-04", "APP_FIXED")[0],
        (100.0, 100.0, 1.0, 0.0), "2021-01-05", 1.0, 1.0,
    )
    book["target"] = 150.0
    planned, read = plan(book, "X", state(106.0), receipt("X", state(106.0), "2021-01-05"), "2021-01-05", "APP_FIXED")
    assert read["action"] == "Raise stop"
    assert planned["stop"] == 95.0
    assert planned["pending"]["kind"] == "raise_stop"
    raised = advance(planned, (105.0, 105.0, 1.0, 0.0), "2021-01-06", 1.0, 1.0)
    assert raised["stop"] == 100.0
    assert raised["raises"][-1]["effective_open"] == "2021-01-06"
    raised["stop"] = 101.0
    slipping = state(106.0, ma20=110.0)
    again, again_read = plan(raised, "X", slipping, receipt("X", slipping, "2021-01-06"), "2021-01-06", "APP_FIXED")
    assert again_read["action"] == "Raise stop"
    assert again["pending"] is None
    assert again["stop"] == 101.0


def test_terminal_valuation_marks_the_final_close_and_leaves_the_last_signal_unfilled(tmp_path, monkeypatch):
    data, prior, out, qqq, _ = flat_tree(tmp_path)
    stock = pd.read_csv(data / "provider" / "AAA.csv")
    stock.loc[stock.Date == "2021-01-08", ["Open", "High", "Low", "Close", "Adj Close"]] = [108, 121, 107, 120, 120]
    stock.to_csv(data / "provider" / "AAA.csv", index=False)
    manifest = json.loads((data / "manifest.json").read_text())
    manifest["files"]["AAA"]["sha256"] = sha(data / "provider" / "AAA.csv")
    (data / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(replay, "native", enter_native)
    assert run_worker(data, prior, out, qqq)["status"] == "included"
    record = load_result(out)
    last = record["traces"]["APP_FIXED"][-1]
    assert record["dates"][-1] == "2021-01-08"
    assert record["curves"]["APP_FIXED"][-1] == pytest.approx(last["cash"] + last["shares"] * 120.0)
    assert last["shares"] > 0
    assert record["pending_final_close"]["APP_FIXED"]["decision_close"] == "2021-01-08"
    assert all(fill["execution_open"] != "2021-01-09" for fill in record["fills"]["APP_FIXED"])
    assert record["curves"]["HOLD_STOCK_25"][-1] == pytest.approx(75000.0 + 25000.0 / 100.0 * 120.0)
    hold = advance(
        plan(new_book(), "X", state(), receipt("X", state(), "2021-01-07"), "2021-01-07", "APP_FIXED")[0],
        (108.0, 120.0, 1.0, 0.0), "2021-01-08", 1.0, 1.0,
    )
    pending, _ = plan(hold, "X", state(90.0), receipt("X", state(90.0), "2021-01-08"), "2021-01-08", "APP_FIXED")
    assert pending["pending"]["kind"] == "exit"
    assert hold["equity"] == pytest.approx(hold["cash"] + hold["shares"] * 120.0)
    assert pending["shares"] == hold["shares"]


def test_certified_cache_reuses_only_hash_verified_identical_calendars(tmp_path):
    data, prior, out, qqq, _ = flat_tree(tmp_path)
    rows, seed, dates = write_prior_tape(data, prior)
    assert rows[0][2] >= 200 and rows[0][3]
    fresh = tmp_path / "fresh"
    assert run_worker(data, prior, fresh, qqq)["status"] == "included"
    reused = load_result(fresh)
    assert reused["reused_calls"] == len(rows)
    assert reused["recomputed_calls"] == 0
    assert str(seed.date()) in reused["source_checks"]
    assert str(dates[0].date()) in reused["source_checks"]
    assert str(dates[-1].date()) in reused["source_checks"]

    def corrupt_checkpoint(stamp, saved):
        if stamp == str(seed.date()):
            saved["action"] = "avoid" if saved.get("action") != "avoid" else "watch"
        return saved

    rewrite_tape(prior, rows, corrupt_checkpoint)
    failed_dir = tmp_path / "checkpoint"
    assert run_worker(data, prior, failed_dir, qqq)["status"] == "failed"
    assert "Certified-cache source mismatch" in load_result(failed_dir)["reason"]

    report_path = prior / "stocks-app50" / "AAA.json"
    payload = json.loads(report_path.read_text())
    payload["identity"]["work/trading-desk/tactical.py"] = "0" * 64
    report_path.write_text(json.dumps(payload))
    assert run_worker(data, prior, tmp_path / "tactical", qqq)["status"] == "failed"
    payload["identity"]["work/trading-desk/tactical.py"] = sha(ROOT / "tactical.py")
    payload["identity"]["work/trading-desk/decision_contract.py"] = "1" * 64
    report_path.write_text(json.dumps(payload))
    assert "receipt contract" in load_result_after(data, prior, tmp_path / "receipt", qqq)["reason"]

    data, prior, out, qqq, _ = flat_tree(tmp_path / "tape")
    write_prior_tape(data, prior)
    tape = prior / "tapes-app50" / "AAA.jsonl.gz"
    tape.write_bytes(tape.read_bytes() + b"\n")
    tape_row = run_worker(data, prior, out, qqq)
    assert tape_row["status"] == "failed"
    assert tape_row["reason"] == "Old state tape checksum mismatch"


def load_result_after(data, prior, out, qqq):
    run_worker(data, prior, out, qqq)
    return load_result(out)


def test_certified_cache_recomputes_when_calendars_differ_or_history_is_short(tmp_path):
    data, prior, out, qqq, index = flat_tree(tmp_path)
    write_prior_tape(data, prior)
    stock = pd.read_csv(data / "provider" / "AAA.csv")
    extra = stock.iloc[[0]].copy()
    extra["Date"] = "2019-12-31"
    pd.concat([extra, stock], ignore_index=True).to_csv(data / "provider" / "AAA.csv", index=False)
    manifest = json.loads((data / "manifest.json").read_text())
    manifest["files"]["AAA"]["sha256"] = sha(data / "provider" / "AAA.csv")
    (data / "manifest.json").write_text(json.dumps(manifest))
    payload = json.loads((prior / "stocks-app50" / "AAA.json").read_text())
    payload["source_sha256"] = manifest["files"]["AAA"]["sha256"]
    (prior / "stocks-app50" / "AAA.json").write_text(json.dumps(payload))
    assert run_worker(data, prior, out, qqq)["status"] == "included"
    record = load_result(out)
    assert record["reused_calls"] == 0
    assert record["recomputed_calls"] > 0

    short = tmp_path / "short"
    data_s, prior_s, out_s, qqq_s, _ = flat_tree(short, end="2021-01-08")
    # Rebuild a short archive whose two-year window stays under 200 bars.
    index = pd.bdate_range("2020-08-03", "2021-01-08")
    assert len(index) < 200
    px = np.full(len(index), 100.0)
    write_provider(data_s / "provider" / "AAA.csv", index, px, px)
    write_provider(data_s / "provider" / "SPY.csv", index, px, px)
    write_provider(qqq_s, index, px, px)
    (data_s / "manifest.json").write_text(json.dumps({
        "files": {
            "AAA": {"sha256": sha(data_s / "provider" / "AAA.csv")},
            "SPY": {"sha256": sha(data_s / "provider" / "SPY.csv")},
        }
    }))
    write_prior_tape(data_s, prior_s)
    assert run_worker(data_s, prior_s, out_s, qqq_s)["status"] == "included"
    short_record = load_result(out_s)
    assert short_record["reused_calls"] == 0
    assert short_record["recomputed_calls"] > 0


def test_provider_hash_mismatch_fails_a_fresh_stock_result(tmp_path, monkeypatch):
    data, prior, out, qqq, _ = flat_tree(tmp_path)
    monkeypatch.setattr(replay, "native", watch_native)
    frame = pd.read_csv(data / "provider" / "AAA.csv")
    frame.loc[frame.Date == "2021-01-08", ["Open", "High", "Low", "Close", "Adj Close"]] = [40, 40.4, 39.6, 40, 40]
    frame.to_csv(data / "provider" / "AAA.csv", index=False)
    row = run_worker(data, prior, out, qqq)
    assert row["status"] == "failed"
    assert row["reason"] == "Provider hash mismatch"


def test_resumed_stock_result_rehashes_provider_spy_and_qqq(tmp_path, monkeypatch):
    """A finished stock file must not survive a changed certified input."""
    data, prior, out, qqq, _ = flat_tree(tmp_path)
    monkeypatch.setattr(replay, "native", watch_native)
    assert run_worker(data, prior, out, qqq)["status"] == "included"
    unchanged = run_worker(data, prior, out, qqq)
    assert unchanged == {"ticker": "AAA", "status": "included", "cached": True}
    original = load_result(out)["curves"]["APP_FIXED"][-1]

    frame = pd.read_csv(data / "provider" / "AAA.csv")
    frame.loc[frame.Date == "2021-01-08", ["Open", "High", "Low", "Close", "Adj Close"]] = [40, 40.4, 39.6, 40, 40]
    frame.to_csv(data / "provider" / "AAA.csv", index=False)
    resumed = run_worker(data, prior, out, qqq)
    assert resumed.get("cached") is not True
    assert resumed["status"] == "failed"
    assert load_result(out)["curves"]["APP_FIXED"][-1] == original

    data, prior, out, qqq, _ = flat_tree(tmp_path / "spy")
    monkeypatch.setattr(replay, "native", watch_native)
    assert run_worker(data, prior, out, qqq)["status"] == "included"
    spy = pd.read_csv(data / "provider" / "SPY.csv")
    spy.loc[spy.Date == "2021-01-08", ["Open", "High", "Low", "Close", "Adj Close"]] = [40, 40.4, 39.6, 40, 40]
    spy.to_csv(data / "provider" / "SPY.csv", index=False)
    manifest = json.loads((data / "manifest.json").read_text())
    manifest["files"]["SPY"]["sha256"] = sha(data / "provider" / "SPY.csv")
    (data / "manifest.json").write_text(json.dumps(manifest))
    spy_resume = run_worker(data, prior, out, qqq)
    assert spy_resume.get("cached") is not True

    data, prior, out, qqq, index = flat_tree(tmp_path / "qqq")
    monkeypatch.setattr(replay, "native", watch_native)
    assert run_worker(data, prior, out, qqq)["status"] == "included"
    px = np.full(len(index), 80.0)
    write_provider(qqq, index, px, px)
    qqq_resume = run_worker(data, prior, out, qqq)
    assert qqq_resume.get("cached") is not True

    data, prior, out, qqq, _ = flat_tree(tmp_path / "legacy")
    monkeypatch.setattr(replay, "native", watch_native)
    assert run_worker(data, prior, out, qqq)["status"] == "included"
    legacy = load_result(out)
    for field in ("spy_sha256", "qqq_sha256", "source_manifest_sha256"):
        legacy.pop(field)
    (out / "stocks" / "AAA.json.gz").write_bytes(gzip.compress(json.dumps(legacy).encode(), mtime=0))
    legacy_resume = run_worker(data, prior, out, qqq)
    assert legacy_resume.get("cached") is not True
    assert legacy_resume["status"] == "failed"
    assert legacy_resume["reason"] == "Cached result input hash mismatch"


def test_report_refuses_an_incomplete_run(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"status": "running"}))
    with pytest.raises(ValueError, match="Incomplete/failed run cannot publish results"):
        report.build(tmp_path)
    assert report.verdict(0.01) == "same"
    assert report.verdict(0.0100001) == "better"
    assert report.verdict(-0.0100001) == "worse"


def test_full_technical_control_stays_outside_the_app_sleeve():
    book = plan_full_technical(new_book(), state(), receipt("X", state(), "2021-01-04"), "2021-01-04")
    filled = advance(book, (100.0, 100.0, 1.0, 0.0), "2021-01-05", 1.0, 1.0)
    assert filled["shares"] == 1000.0
    assert filled["cash"] == 0.0
