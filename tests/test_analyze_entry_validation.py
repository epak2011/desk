import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("analyze_entry_validation", ROOT / "scripts/analyze_entry_validation.py")
study = importlib.util.module_from_spec(spec)
spec.loader.exec_module(study)


@pytest.fixture(scope="module")
def cal():
    return study.calendar()


def make_series(cal, n=12):
    dates = cal[cal >= "2024-01-02"][:n]
    p = pd.DataFrame({
        "Open": np.linspace(50, 61, n),
        "High": np.linspace(50, 61, n) + 2,
        "Low": np.linspace(50, 61, n) - 2,
        "Close": np.linspace(50, 61, n) + 1,
        "Volume": 1000.0,
        "Dividends": 0.0,
        "Stock Splits": 0.0,
    }, index=dates)
    p["Adj Close"] = p.Close
    return p


def test_monthly_origins_and_maturity(cal):
    rows = study.origins(cal)
    first = rows[0]
    assert first["origin"] == "2021-01-04"
    assert first["decision"] == "2020-12-31"
    assert first["end"] - first["o"] == 62
    assert sum(r["mature"] for r in rows if r["horizon"] == 63) == 58
    assert sum(r["mature"] for r in rows if r["horizon"] == 252) == 48
    assert not any(r["mature"] for r in rows if r["horizon"] == 252 and r["year"] == 2025)


def test_entry_uses_following_open_and_never_forces_purchase():
    labels = {9: "watch", 10: "hold_off", 11: "enter_now", 12: "avoid"}
    fill, observed, problem = study.find_entry(10, 3, lambda i: {"action": labels.get(i, "watch")})
    assert fill == 12 and problem is None
    assert observed == [(9, "watch"), (10, "hold_off"), (11, "enter_now")]

    # A signal on the final close cannot fill inside the window.
    fill, _, problem = study.find_entry(10, 3, lambda i: {"action": "accumulate" if i == 12 else "avoid"})
    assert fill is None and problem is None

    fill, _, problem = study.find_entry(10, 3, lambda i: None)
    assert fill is None and problem.startswith("unavailable_signal")


def test_nominal_accounting_matches_independent_daily_wallet(cal):
    p = make_series(cal)
    p.loc[p.index[0], "Dividends"] = 3.0
    p.loc[p.index[2], "Stock Splits"] = 2.0
    p.loc[p.index[3], "Dividends"] = 1.5
    p.loc[p.index[5], "Stock Splits"] = 0.5
    s = study.Series("DEMO", p, cal)
    o = int(cal.get_loc(p.index[0]))
    result = study.account(s, o, o + 11, o, trace=True)

    shares = study.CAPITAL / s.open[o]
    cash = 0.0
    for t in range(o + 1, o + 12):
        shares *= s.split[t]
        cash += shares * s.div[t]
    assert result["shares"] == pytest.approx(shares)
    assert result["cash"] == pytest.approx(cash)
    assert result["terminal"] == pytest.approx(cash + shares * s.close[o + 11])
    assert result["cash"] == pytest.approx(study.CAPITAL / 50 * 1.5)
    assert [e["event"] for e in result["events"]].count("dividend") == 1

    later = study.account(s, o, o + 11, o + 11)
    assert later["cash"] == 0
    assert later["terminal"] == pytest.approx(study.CAPITAL / p.Open.iloc[-1] * p.Close.iloc[-1])
    never = study.account(s, o, o + 11, None)
    assert never["terminal"] == study.CAPITAL
    with pytest.raises(ValueError):
        study.account(s, o, o + 11, o + 12)


def test_flat_prices_and_missing_prices(cal):
    p = make_series(cal)
    p[["Open", "High", "Low", "Close", "Adj Close"]] = 100.0
    s = study.Series("DEMO", p, cal)
    o = int(cal.get_loc(p.index[0]))
    assert study.account(s, o, o + 5, o)["terminal"] == pytest.approx(study.CAPITAL)
    assert study.account(s, o, o + 5, o + 3)["terminal"] == pytest.approx(study.CAPITAL)
    p.loc[p.index[2], "Open"] = np.nan
    with pytest.raises(ValueError):
        study.validate_provider(p, cal)


def test_stock_aggregation_gives_equal_weight_to_years():
    rows = []
    # One stock: +3 in 2021, and three -1 observations in 2022.
    for year, gaps in ((2021, [3.0]), (2022, [-1.0, -1.0, -1.0])):
        for j, gap in enumerate(gaps):
            rows.append({
                "ticker": "AAA", "year": year, "horizon": 63, "status": "scored",
                "gap_pp": gap, "rules_return_pct": gap, "control_return_pct": 0.0,
                "waiting_sessions": 0, "never_bought": False, "waiting_cash_fraction": 0.0,
                "control_return_during_wait_pct": 0.0, "entry_price_difference_pct": 0.0,
                "fill_at_or_below_signal_stop": False,
                "rules_max_drawdown_pct": 0.0, "control_max_drawdown_pct": 0.0,
            })
    rows.append({"ticker": "BBB", "year": 2021, "horizon": 63, "status": "blocked"})
    _, stock, summary = study.aggregate(pd.DataFrame(rows))
    assert stock.iloc[0].mean_gap_pp == pytest.approx(1.0)
    primary = summary[(summary.horizon == 63) & (summary.aggregation == "stocks_equal_years")].iloc[0]
    assert primary.denominator == 1 and primary.better == 1
    assert primary.blocked_windows == 1
    secondary = summary[(summary.horizon == 63) & (summary.aggregation == "secondary_overlapping_windows")].iloc[0]
    assert secondary.denominator == 4 and secondary.worse == 3
    assert study.classify(.01) == "same"
    assert study.classify(-.01) == "same"
    assert study.classify(-.0101) == "worse"
