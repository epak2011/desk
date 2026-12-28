import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("analyze_app_fixed", ROOT / "scripts/analyze_app_fixed.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


def state(price=100.0, **changes):
    base = {
        "action": "enter_now", "price": price, "stop": 95.0, "t1": 120.0,
        "ma20": 98.0, "ma50": 95.0, "ma200": 90.0, "rsi14": 55.0,
        "setup_score": 8.0, "rs": 1.1, "entry_size": None,
    }
    base.update(changes)
    return base


def decide(book, current, day):
    return app.plan(book, "X", current, app.receipt_for("X", current, day), day)


def opened():
    book = decide(app.new_book(), state(), "2021-01-04")
    assert book["pending"]["dollars"] == 6250.0
    assert book["shares"] == 0
    return app.advance(book, (100.0, 100.0, 1.0, 0.0), "2021-01-05")


def test_starter_entry_and_later_add():
    book = opened()
    assert book["shares"] == pytest.approx(62.5)
    assert book["cash"] == pytest.approx(93750.0)
    assert book["stop"] == 95.0
    assert book["target"] == 120.0
    book = decide(book, state(101.0, entry_size="full"), "2021-01-05")
    assert book["pending"]["kind"] == "buy"
    book = app.advance(book, (101.0, 102.0, 1.0, 0.0), "2021-01-06")
    assert book["fills"][-1]["kind"] == "add"
    assert book["stop"] == 95.0
    assert book["target"] == 120.0
    assert book["shares"] * 101.0 <= app.BUDGET + 1e-6


def test_invalid_opening_stop_cancels_buy():
    book = decide(app.new_book(), state(), "2021-01-04")
    book = app.advance(book, (94.0, 95.0, 1.0, 0.0), "2021-01-05")
    assert book["shares"] == 0
    assert book["cancels"][-1]["kind"] == "invalid_open_invalidation"
    assert book["cash"] == app.ACCOUNT


def test_trim_once_and_break_even_raise():
    book = opened()
    hot = state(125.0, ma20=110.0, rsi14=75.0)
    book = decide(book, hot, "2021-01-05")
    assert book["advice"][-1]["holding_action"] == "Take profit"
    assert book["pending"]["kind"] == "trim"
    book = app.advance(book, (130.0, 125.0, 1.0, 0.0), "2021-01-06")
    assert book["shares"] == pytest.approx(62.5 * 2 / 3)
    assert book["stop"] == 100.0
    book = decide(book, hot, "2021-01-06")
    assert book["pending"] is None
    assert book["trimmed"] is True


def test_saved_stop_and_structural_exit_fill_next_open():
    book = opened()
    book = decide(book, state(90.0), "2021-01-05")
    assert book["pending"]["kind"] == "exit"
    book = app.advance(book, (85.0, 87.0, 1.0, 0.0), "2021-01-06")
    assert book["shares"] == 0
    assert book["fills"][-1]["price"] == 85.0
    assert book["trimmed"] is False

    book = opened()
    broken = state(80.0, action="avoid", ma50=90.0, ma200=95.0, stop=70.0)
    book["stop"] = 70.0
    book = decide(book, broken, "2021-01-05")
    assert book["advice"][-1]["holding_action"] == "Exit"
    book = app.advance(book, (79.0, 78.0, 1.0, 0.0), "2021-01-06")
    assert book["shares"] == 0


def test_reentry_resets_trim_eligibility():
    book = opened()
    book = decide(book, state(125.0, ma20=110.0, rsi14=75.0), "2021-01-05")
    book = app.advance(book, (130.0, 125.0, 1.0, 0.0), "2021-01-06")
    book = decide(book, state(90.0), "2021-01-06")
    book = app.advance(book, (88.0, 89.0, 1.0, 0.0), "2021-01-07")
    assert book["shares"] == 0 and book["trimmed"] is False
    book = decide(book, state(100.0), "2021-01-07")
    assert book["pending"]["kind"] == "buy"
    book = app.advance(book, (100.0, 101.0, 1.0, 0.0), "2021-01-08")
    assert book["fills"][-1]["kind"] == "entry"
    assert book["trimmed"] is False
    book = decide(book, state(125.0, ma20=110.0, rsi14=75.0), "2021-01-08")
    assert book["pending"]["kind"] == "trim"


def test_split_dividend_and_end_mark():
    book = decide(app.new_book(), state(), "2021-01-04")
    book = app.advance(book, (50.0, 50.0, 2.0, 0.0), "2021-01-05")
    assert book["shares"] == pytest.approx(125.0)
    assert book["stop"] == pytest.approx(47.5)
    book = app.advance(book, (50.0, 51.0, 1.0, 1.0), "2021-01-06")
    assert book["cash"] == pytest.approx(93875.0)
    assert book["equity"] == pytest.approx(93875.0 + 125.0 * 51.0)

    bars = {
        "2021-01-05": (50.0, 50.0, 2.0, 0.0),
        "2021-01-06": (50.0, 51.0, 1.0, 1.0),
    }
    marks = app.independent_wallet(book["fills"], bars, list(bars))
    assert marks[-1] == pytest.approx(book["equity"])
    control = app.holding_control(bars, list(bars))
    # First-session split is already in the opening price; the control buys afterward.
    assert control[-1] == pytest.approx(75000.0 + 500.0 * 51.0 + 500.0)


def test_receipt_price_controls_exit_before_new_entry():
    book = opened()
    book = decide(book, state(95.00000000001), "2021-01-05")
    assert book["advice"][-1]["holding_action"] == "Exit"
    assert book["pending"]["kind"] == "exit"


def test_raise_stop_only_upward():
    book = opened()
    book["target"] = 150.0
    book = decide(book, state(106.0), "2021-01-05")
    assert book["advice"][-1]["holding_action"] == "Raise stop"
    book = app.advance(book, (105.0, 105.0, 1.0, 0.0), "2021-01-06")
    assert book["stop"] == 100.0
    book = decide(book, state(104.0), "2021-01-06")
    assert book["pending"] is None or book["pending"]["kind"] != "raise_stop" or book["stop"] == 100.0
