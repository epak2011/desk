import importlib.util
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


app = load("analyze_app_fixed", "scripts/analyze_app_fixed.py")
cont = load("analyze_app_fixed_continuous", "scripts/analyze_app_fixed_continuous.py")


def state(price=100.0, **changes):
    base = {
        "action": "enter_now", "price": price, "stop": 95.0, "t1": 120.0,
        "ma20": 98.0, "ma50": 95.0, "ma200": 90.0, "rsi14": 55.0,
        "setup_score": 8.0, "rs": 1.1, "entry_size": None,
    }
    base.update(changes)
    return base


def test_decomposition_identity_and_units():
    parts = cont.decompose(98000.0, 101000.0, 106000.0)
    assert parts["gap_dollars"] == pytest.approx(-8000.0)
    assert parts["initial_wait_and_size_dollars"] == pytest.approx(-5000.0)
    assert parts["subsequent_management_dollars"] == pytest.approx(-3000.0)
    assert parts["gap_account_pp"] == pytest.approx(-8.0)
    assert parts["initial_wait_and_size_account_pp"] == pytest.approx(-5.0)
    assert parts["subsequent_management_account_pp"] == pytest.approx(-3.0)
    assert parts["gap_stock_budget_pp"] == pytest.approx(-32.0)


def test_entry_matched_hold_clones_first_buy_and_never_trades():
    dates = ["2021-01-05", "2021-01-06", "2021-01-07"]
    bars = {
        "2020-12-31": (100.0, 100.0, 1.0, 0.0),
        "2021-01-05": (100.0, 100.0, 1.0, 0.0),
        "2021-01-06": (110.0, 100.0, 1.0, 0.0),
        "2021-01-07": (90.0, 90.0, 1.0, 0.0),
    }
    states = {day: app.compact(state()) for day in ["2020-12-31", *dates]}
    # Force a later exit by dropping the price through the saved stop after the add window.
    states["2021-01-06"] = app.compact(state(90.0))

    class Series:
        nominal = None

    # simulate() loads bars through app.bars_for. Drive the account helpers directly instead.
    book = app.plan(app.new_book(), "X", states["2020-12-31"], app.receipt_for("X", states["2020-12-31"], "2020-12-31"), "2020-12-31")
    book = app.advance(book, bars["2021-01-05"], "2021-01-05")
    assert book["fills"][-1]["kind"] == "entry"
    clone_cash, clone_shares = book["cash"], book["shares"]
    matched = cont.mark_matched(cont.clone_matched(clone_cash, clone_shares), bars["2021-01-05"][1])
    book = app.plan(book, "X", states["2021-01-06"], app.receipt_for("X", states["2021-01-06"], "2021-01-05"), "2021-01-05")
    book = app.advance(book, bars["2021-01-06"], "2021-01-06")
    matched = cont.advance_matched(matched, bars["2021-01-06"])
    assert book["shares"] == 0
    assert matched["shares"] == pytest.approx(clone_shares)
    assert matched["cash"] == pytest.approx(clone_cash)
    rebuilt = cont.matched_wallet("2021-01-05", clone_cash, clone_shares, bars, dates[:2])
    assert rebuilt[-1] == pytest.approx(matched["equity"])
    hold = app.holding_control(bars, dates[:2])
    parts = cont.decompose(book["equity"], matched["equity"], hold[-1])
    assert parts["gap_dollars"] == pytest.approx(
        parts["initial_wait_and_size_dollars"] + parts["subsequent_management_dollars"]
    )
    # The matched account kept the first-buy shares while APP_FIXED sold them.
    assert matched["equity"] != pytest.approx(book["equity"])


def test_never_entry_matched_account_stays_cash():
    marks = cont.matched_wallet(None, None, None, {"2021-01-05": (10.0, 12.0, 1.0, 0.0)}, ["2021-01-05"])
    assert marks == [app.ACCOUNT]
    parts = cont.decompose(app.ACCOUNT, app.ACCOUNT, 101000.0)
    assert parts["subsequent_management_dollars"] == pytest.approx(0.0)
    assert parts["initial_wait_and_size_dollars"] == pytest.approx(-1000.0)


def test_clone_day_does_not_repeat_split_or_dividend():
    bars = {
        "2021-01-05": (50.0, 50.0, 2.0, 1.0),
        "2021-01-06": (50.0, 51.0, 1.0, 0.5),
    }
    # Post-fill clone already includes the first session. Later session applies the new split economics.
    marks = cont.matched_wallet("2021-01-05", 93750.0, 125.0, bars, ["2021-01-05", "2021-01-06"])
    assert marks[0] == pytest.approx(93750.0 + 125.0 * 50.0)
    assert marks[1] == pytest.approx(93750.0 + 125.0 * 0.5 + 125.0 * 51.0)


class FakeSeries:
    def __init__(self, bars):
        index = pd.to_datetime(list(bars))
        self.nominal = pd.DataFrame(
            {
                "Open": [bars[day][0] for day in bars],
                "Close": [bars[day][1] for day in bars],
                "Stock Splits": [bars[day][2] for day in bars],
                "Dividends": [bars[day][3] for day in bars],
            },
            index=index,
        )


def test_simulate_reconciles_clone_split_and_never_entry():
    dates = ["2021-01-05", "2021-01-06"]
    bars = {
        "2020-12-31": (100.0, 100.0, 1.0, 0.0),
        "2021-01-05": (50.0, 50.0, 2.0, 0.0),
        "2021-01-06": (50.0, 55.0, 1.0, 1.0),
    }
    states = {
        day: app.compact(state(50.0 if day != "2020-12-31" else 100.0, stop=47.5 if day != "2020-12-31" else 95.0))
        for day in ["2020-12-31", *dates]
    }
    account, reason = cont.simulate("X", states, FakeSeries(bars), dates)
    assert reason is None
    assert account["never_entry"] is False
    assert account["first_buy"] == "2021-01-05"
    # Seed close 100 plans the buy. The first session split is already in the opening price.
    assert account["clone_shares"] == pytest.approx(6250.0 / 50.0)
    assert account["matched_error"] == pytest.approx(0.0)
    assert account["wallet_error"] == pytest.approx(0.0)
    assert account["gap_dollars"] == pytest.approx(
        account["initial_wait_and_size_dollars"] + account["subsequent_management_dollars"]
    )

    flat = {day: app.compact(state(action="avoid")) for day in ["2020-12-31", *dates]}
    missed, reason = cont.simulate("X", flat, FakeSeries(bars), dates)
    assert reason is None
    assert missed["never_entry"] is True
    assert missed["equity"][-1] == pytest.approx(app.ACCOUNT)
    assert missed["matched_equity"][-1] == pytest.approx(app.ACCOUNT)
    assert missed["subsequent_management_dollars"] == pytest.approx(0.0)


def test_summary_keeps_never_entry_when_blocked_rows_make_the_column_object():
    rows = pd.DataFrame([
        {
            "ticker": "AAA", "status": "scored", "never_entry": False, "never_reentered": False,
            "gap_account_pp": -1.0, "gap_stock_budget_pp": -4.0, "gap_dollars": -1000.0,
            "initial_wait_and_size_account_pp": -0.4, "subsequent_management_account_pp": -0.6,
            "initial_wait_and_size_dollars": -400.0, "subsequent_management_dollars": -600.0,
            "initial_wait_and_size_stock_budget_pp": -1.6, "subsequent_management_stock_budget_pp": -2.4,
            "app_return_account_pct": 1.0, "hold_return_account_pct": 2.0, "matched_return_account_pct": 1.6,
            "app_drawdown_pct": -1.0, "hold_drawdown_pct": -2.0, "matched_drawdown_pct": -1.5,
            "first_buy_dollars": 6250.0,
        },
        {"ticker": "BBB", "status": "blocked", "reason": "missing_seed_state"},
    ])
    scored, summary = cont.summarize(rows)
    assert summary["stocks"] == 1
    assert summary["never_entry_stocks"] == 0
    assert summary["entered_stocks"] == 1
    assert summary["mean_reconciliation_error_dollars"] == pytest.approx(0.0)


def test_helpful_and_harmful_exit_labels_are_interval_comparisons():
    dates = ["2021-01-05", "2021-01-06", "2021-01-07"]
    bars = {
        "2021-01-05": (100.0, 100.0, 1.0, 0.0),
        "2021-01-06": (80.0, 80.0, 1.0, 0.0),
        "2021-01-07": (70.0, 70.0, 1.0, 0.0),
    }
    fills = [{
        "kind": "exit", "execution_open": "2021-01-05", "shares": 10.0,
        "notional": 1000.0, "advice": "Exit",
    }]
    rows = cont.exit_intervals(fills, bars, dates)
    assert rows[0]["label"] == "helpful"
    assert rows[0]["reentered"] is False
    assert rows[0]["hold_value"] == pytest.approx(700.0)

    bars["2021-01-07"] = (120.0, 120.0, 1.0, 0.0)
    rows = cont.exit_intervals(fills, bars, dates)
    assert rows[0]["label"] == "harmful"
