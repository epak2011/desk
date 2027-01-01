"""Independent Codex review boundaries for the four audit follow-up branches."""
from datetime import datetime, timezone
import numpy as np
import pandas as pd
import canonical_alerts
import date_aligned_rs


def history(n=400):
    dates = pd.bdate_range('2024-01-01', periods=n)
    close = 100 * np.power(1.001, np.arange(n))
    return pd.DataFrame({'Open': close, 'High': close * 1.02, 'Low': close * .98,
                         'Close': close, 'Volume': 1e6}, index=dates)


def test_benchmark_future_rows_cannot_change_historical_regime():
    benchmark = history()
    stock = benchmark.iloc[:-25].copy()
    perturbed = benchmark.copy()
    perturbed.loc[perturbed.index > stock.index[-1], 'Close'] *= .1
    before = date_aligned_rs.compute(stock, benchmark)
    after = date_aligned_rs.compute(stock, perturbed)
    assert before['market_regime'] == after['market_regime']
    assert before['rs'] == after['rs']
    assert before['rs_delta'] == after['rs_delta']


def test_missing_benchmark_produces_no_decision():
    assert date_aligned_rs.compute(history(), None) is None


def test_duplicate_benchmark_sessions_are_not_silently_chosen():
    frame = history()
    duplicate = pd.concat([frame, frame.iloc[-1:]]).sort_index()
    assert date_aligned_rs.compute(frame, duplicate) is None


def test_three_month_benchmark_gap_cannot_be_stretched_into_current_evidence():
    frame = history()
    assert date_aligned_rs.compute(frame, frame.iloc[:-65]) is None


def test_fresh_receipt_does_not_make_undated_fallback_price_current():
    now = datetime(2026, 12, 29, 16, 0, tzinfo=timezone.utc)
    rules = {'DEMO': {'decision_receipt': {'action': 'enter_now', 'price': 100,
                                         'captured_at': now.isoformat()}}}
    row = canonical_alerts.rows(['DEMO'], rules=rules, markets={}, now=now)[0]
    assert row['market_fresh'] is False
