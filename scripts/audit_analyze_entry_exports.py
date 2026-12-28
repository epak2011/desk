"""Independent checks of exported entry-study arithmetic and action timing.

No study accounting helpers, raw provider data, downloads or new signals.
This checks exported internal consistency, not source-price accuracy.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


def audit(folder):
    windows = pd.read_csv(folder / 'windows.csv.gz')
    signals = pd.read_csv(folder / 'signals.csv.gz')
    ledger = pd.read_csv(folder / 'action-ledger.csv.gz')
    stocks = pd.read_csv(folder / 'stocks.csv')
    summary = pd.read_csv(folder / 'summary.csv')
    scored = windows[windows.status.eq('scored')].copy()
    assert not scored.duplicated(['ticker', 'origin', 'horizon']).any()
    assert np.allclose(scored.gap_pp, scored.rules_return_pct - scored.control_return_pct, atol=1e-6, rtol=0)
    for arm in ('rules', 'control'):
        assert np.allclose(scored[arm + '_return_pct'], 100 * (scored[arm + '_terminal'] / 10000 - 1), atol=1e-5, rtol=0)
    yearly = scored.groupby(['ticker', 'year', 'horizon']).gap_pp.mean()
    combined = yearly.groupby(['ticker', 'horizon']).mean().rename('recomputed')
    joined = stocks.merge(combined, on=['ticker', 'horizon'], validate='one_to_one')
    assert len(joined) == len(stocks)
    assert np.allclose(joined.mean_gap_pp, joined.recomputed, atol=1e-6, rtol=0)
    counts = []
    for horizon, rows in joined.groupby('horizon'):
        better = int((rows.recomputed > .01).sum())
        worse = int((rows.recomputed < -.01).sum())
        same = len(rows) - better - worse
        expected = summary[(summary.horizon == horizon) & (summary.aggregation == 'stocks_equal_years')].iloc[0]
        assert (len(rows), better, same, worse) == tuple(int(expected[k]) for k in ('denominator', 'better', 'same', 'worse'))
        counts.append(dict(horizon=int(horizon), stocks=len(rows), better=better, same=same, worse=worse))
    terminal = ledger[ledger.event.eq('terminal_mark')].copy()
    assert len(terminal) == 2 * len(scored)
    assert np.allclose(terminal.equity, terminal.cash + terminal.shares * terminal.price, atol=.01, rtol=0)
    entry_sets = {}
    for ticker, rows in signals.groupby('ticker'):
        assert not rows.date.duplicated().any()
        entries = rows[rows.action.isin(['enter', 'enter_now', 'accumulate'])].date.sort_values().to_numpy()
        entry_sets[ticker] = entries
    import exchange_calendars
    cal = exchange_calendars.get_calendar('XNYS', start='2020-01-01', end='2026-12-31')
    sessions = [str(x.date()) for x in cal.sessions]
    positions = {day: i for i, day in enumerate(sessions)}
    timing_checks = 0
    for row in scored.itertuples():
        o, e = positions[row.origin], positions[row.endpoint]
        assert e - o + 1 == row.horizon
        first_close, final_close = sessions[o - 1], sessions[e - 1]
        entries = entry_sets[row.ticker]
        n = int(np.searchsorted(entries, first_close))
        first = entries[n] if n < len(entries) and entries[n] <= final_close else None
        never = str(row.never_bought).lower() == 'true'
        if first is None:
            assert never and pd.isna(row.fill_date)
            assert abs(row.rules_terminal - 10000) < 1e-6
        else:
            assert not never and row.signal_date == first
            assert row.fill_date == sessions[positions[first] + 1]
        timing_checks += 1
    return dict(passed=True, exported_windows=len(windows), scored_windows=len(scored),
                terminal_cash_share_checks=len(terminal), first_signal_next_open_checks=timing_checks,
                primary_stock_counts=counts,
                limitations='Export consistency only; not independent raw-price, dividend or universe certification.')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--folder', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    result = audit(args.folder)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))
