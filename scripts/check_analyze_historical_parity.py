"""Small real-data parity/causality check, not a financial backtest.

Uses existing local free-provider CSVs; writes derived QA only. No downloads.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import analyze_decision_adapter as adapter
import tactical


def load(folder, symbol, start):
    path = folder / (symbol + '.csv')
    frame = pd.read_csv(path, parse_dates=['Date']).set_index('Date')
    if frame.index.has_duplicates or not frame.index.is_monotonic_increasing:
        raise ValueError('Provider dates must be unique and sorted: ' + symbol)
    ratio = frame['Adj Close'] / frame['Close']
    for column in ('Open', 'High', 'Low', 'Close'):
        frame[column] = frame[column] * ratio
    return frame.loc[start:].copy(), hashlib.sha256(path.read_bytes()).hexdigest()


def run(folder):
    records = []
    hashes = {}
    fields = ('action', 'entry_size', 'price', 'trigger', 'invalidation', 'invariant_issues')
    for cutoff in ('2022-12-30T21:00:00+00:00', '2025-12-31T21:00:00+00:00'):
        day = pd.Timestamp(cutoff).tz_localize(None).normalize()
        start = day - pd.DateOffset(years=2)
        benchmark, hashes['SPY'] = load(folder, 'SPY', start)
        for symbol in ('AAPL', 'MSFT', 'NVDA'):
            history, hashes[symbol] = load(folder, symbol, start)
            if history.loc[:day].empty or history.index.max() < day:
                raise ValueError('Required checkpoint coverage unavailable: ' + symbol)
            original = adapter.replay_completed_close(symbol, history, benchmark, as_of=cutoff)
            direct = tactical.compute(history.loc[:day], benchmark.loc[:day])
            direct = tactical.apply_extension_execution_overlay(direct) or direct
            for field in ('action', 'price', 'entry', 'stop', 'entry_size', 'setup_score', 'trigger'):
                if json.dumps(original['state'].get(field), sort_keys=True, default=str) != json.dumps(direct.get(field), sort_keys=True, default=str):
                    raise AssertionError('Shared adapter mismatch: ' + symbol + '/' + field)
            poison = history.copy()
            poison.loc[poison.index > day, ['Open', 'High', 'Low', 'Close']] *= 1000
            poisoned_bench = benchmark.copy()
            poisoned_bench.loc[poisoned_bench.index > day, ['Open', 'High', 'Low', 'Close']] *= 0.001
            again = adapter.replay_completed_close(symbol, poison, poisoned_bench, as_of=cutoff)
            for field in fields:
                if original['receipt'][field] != again['receipt'][field]:
                    raise AssertionError('Future-data dependency: ' + symbol + '/' + field)
            records.append({'symbol': symbol, 'cutoff': cutoff, 'action': direct['action'],
                            'parity': True, 'future_price_perturbation': True})
    root = Path(__file__).resolve().parents[1]
    source_hashes = {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                     for name in ('analyze_decision_adapter.py', 'analyze_contract.py', 'tactical.py', 'decision_contract.py', 'position_policy.py', 'scripts/check_analyze_historical_parity.py')}
    return {'kind': 'limited real-data source parity QA; not P&L or broad validation',
            'source_sha256': source_hashes,
            'provider_sha256': hashes, 'checks': records}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = run(args.provider)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'checkpoints': len(result['checks']), 'output': str(args.output)}))
