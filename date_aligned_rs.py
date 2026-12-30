"""Date-aligned relative strength for the technical engine.

``tactical.compute`` compares the last 60 bars of each series by position and
slices the benchmark for the prior comparison by the stock's row count. This
adapter places the latest benchmark close on or before each stock date next to
that date, so both comparisons span the same dates. ``tactical.py`` is left
unchanged for the frozen studies that hash it.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

import tactical

VERSION = "date-aligned-rs-v1"
WINDOW = 60
PRIOR_OFFSET = 10
# Daily bars can be unfinished; permit at most one NYSE session of carry.
# This coverage guard is not a current-price freshness certification.
MAX_CARRY_SESSIONS = 1


def _days(index) -> pd.DatetimeIndex:
    if not isinstance(index, pd.DatetimeIndex):
        index = pd.DatetimeIndex([pd.Timestamp(value).tz_localize(None) if pd.Timestamp(value).tzinfo
                                  else pd.Timestamp(value) for value in index])
    if index.tz is not None:
        index = index.tz_localize(None)
    return index.normalize()


def _positions(stock, bench):
    stock_days, bench_days = _days(stock.index), _days(bench.index)
    if stock_days.hasnans or bench_days.hasnans or not stock_days.is_unique or not bench_days.is_unique:
        raise ValueError("Price histories must contain unique valid session dates.")
    if not (stock_days.is_monotonic_increasing and bench_days.is_monotonic_increasing):
        raise ValueError("Price histories must be sorted by date.")
    return bench_days.searchsorted(stock_days, side="right") - 1


def align_benchmark(stock, bench):
    """Return benchmark rows matched to each stock date without looking ahead."""
    positions = _positions(stock, bench)
    first_needed = max(0, len(stock) - PRIOR_OFFSET - WINDOW)
    if len(positions) and (positions[first_needed:] < 0).any():
        raise ValueError("Benchmark history does not cover the relative-strength window.")
    # A finite as-of carry permits weekends/holidays and unfinished daily bars,
    # but cannot turn months of absent SPY observations into comparison evidence.
    if len(stock) and len(bench):
        stock_day, bench_day = _days(stock.index)[-1], _days(bench.index)[-1]
        if bench_day < stock_day:
            import exchange_calendars
            calendar = exchange_calendars.get_calendar("XNYS")
            missing = calendar.sessions_in_range(bench_day + pd.Timedelta(days=1), stock_day)
            if len(missing) > MAX_CARRY_SESSIONS:
                raise ValueError("Benchmark comparison coverage is outdated.")
    # Rows before the comparison windows are never read by relative strength.
    aligned = bench.iloc[positions.clip(min=0)].copy()
    aligned.index = stock.index
    return aligned


def _window(stock, bench_days):
    n = min(len(stock), len(bench_days), WINDOW)
    days = _days(stock.index)
    return {"stock_start": str(days[-n].date()), "stock_end": str(days[-1].date()),
            "benchmark_start": str(bench_days[-n].date()), "benchmark_end": str(bench_days[-1].date())}


def legacy_windows(stock, bench):
    """Dates compared by the positional ``tactical.compute`` implementation."""
    prior = stock.iloc[:-PRIOR_OFFSET]
    bench_days = _days(bench.index)
    return {"current": _window(stock, bench_days), "prior": _window(prior, bench_days[:len(prior)])}


def windows(stock, bench):
    """Dates compared by this adapter."""
    align_benchmark(stock, bench)
    matched = _days(bench.index)[_positions(stock, bench).clip(min=0)]
    return {"current": _window(stock, matched),
            "prior": _window(stock.iloc[:-PRIOR_OFFSET], matched[:-PRIOR_OFFSET])}


def compute(stock, bench, atr_threshold=0.015):
    if stock is None or bench is None or len(stock) < 50 or len(bench) == 0:
        return None
    try:
        cutoff = _days(stock.index)[-1]
        bench = bench.loc[_days(bench.index) <= cutoff]
        if len(bench) == 0:
            return None
        aligned = align_benchmark(stock, bench)
    except (ValueError, KeyError, TypeError, IndexError):
        return None
    state = tactical.compute(stock, aligned, atr_threshold)
    if state:
        state = dict(state)
        state["market_regime"] = tactical.market_regime(bench)
        state["rs_alignment_version"] = VERSION
    return state


def replay(histories, benchmark, **kwargs):
    """Run ``backtest_runner.replay`` with this adapter under its own identity."""
    import backtest_runner

    if "compute" in kwargs:
        raise ValueError("This replay fixes its own compute function.")

    def run(stock, bench):
        state = compute(stock, bench)
        return tactical.apply_extension_execution_overlay(state) if state else None

    report = backtest_runner.replay(histories, benchmark, compute=run, **kwargs)
    name = Path(__file__).name
    source = Path(__file__).read_text()
    report["frozen_sources"][name] = source
    report["code_sha256"][name] = hashlib.sha256(source.encode()).hexdigest()
    report["rs_alignment_version"] = VERSION
    for manifest in report["strategy_manifests"].values():
        manifest.pop("strategy_id", None)
        manifest["rs_alignment_version"] = VERSION
        manifest["source_sha256"] = report["code_sha256"]
        manifest["strategy_id"] = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    return report
