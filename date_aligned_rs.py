"""Date-aligned relative strength for the technical engine.

``tactical.compute`` compares the last 60 bars of each series by position and
slices the benchmark for the prior comparison by the stock's row count.

As-of session convention (``date-aligned-rs-v1``):
- Each bar belongs to the calendar date of its index in its own timezone.
- Each stock date uses the latest benchmark close on or before that date, so a
  weekend or holiday crypto bar uses the previous SPY session. Later benchmark
  bars are never used.
- Across both comparison windows, at most one NYSE session may lie after the
  matched benchmark session and on or before the stock date. Weekends and
  exchange holidays cost nothing, and one session of carry allows for an
  unfinished daily bar. This guards comparison coverage only. It does not
  certify that a price is current.
- Missing, empty, malformed, unsorted or duplicate dates produce no decision.

``tactical.py`` is left unchanged for the frozen studies that hash it.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

import tactical

VERSION = "date-aligned-rs-v1"
REPLAY_ID = "date-aligned-rs-replay-v1"
WINDOW = 60
PRIOR_OFFSET = 10
MAX_CARRY_SESSIONS = 1
CONVENTION = ("Latest benchmark close on or before each stock date, carried over at most "
              f"{MAX_CARRY_SESSIONS} NYSE session.")


def _day(value):
    if not isinstance(value, (str, date)):
        raise ValueError("Price history dates must be dates.")
    try:
        stamp = pd.Timestamp(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Malformed price history date: {value!r}") from exc
    return stamp.tz_localize(None) if stamp is not pd.NaT and stamp.tzinfo is not None else stamp


def _days(index) -> pd.DatetimeIndex:
    if not isinstance(index, pd.DatetimeIndex):
        index = pd.DatetimeIndex([_day(value) for value in index])
    if index.hasnans:
        raise ValueError("Price history has a missing date.")
    if index.tz is not None:
        index = index.tz_localize(None)
    return index.normalize()


@lru_cache(maxsize=1)
def _sessions():
    import exchange_calendars
    return exchange_calendars.get_calendar("XNYS").sessions


def _carried(matched, stock_days):
    """NYSE sessions after each matched benchmark day, through the stock day."""
    sessions = _sessions()
    if matched.min() >= sessions[0] and stock_days.max() <= sessions[-1]:
        return sessions.searchsorted(stock_days, side="right") - sessions.searchsorted(matched, side="right")
    # Outside the published calendar, count weekdays.
    one = np.timedelta64(1, "D")
    return np.busday_count(matched.values.astype("datetime64[D]") + one,
                           stock_days.values.astype("datetime64[D]") + one)


def _positions(stock, bench):
    stock_days, bench_days = _days(stock.index), _days(bench.index)
    if bench_days.has_duplicates:
        raise ValueError("Benchmark history has duplicate dates.")
    if stock_days.has_duplicates:
        raise ValueError("Price history has duplicate dates.")
    if not (stock_days.is_monotonic_increasing and bench_days.is_monotonic_increasing):
        raise ValueError("Price histories must be sorted by date.")
    positions = bench_days.searchsorted(stock_days, side="right") - 1
    first_needed = max(0, len(stock) - PRIOR_OFFSET - WINDOW)
    needed = positions[first_needed:]
    if len(needed) and (needed < 0).any():
        raise ValueError("Benchmark history does not cover the relative-strength window.")
    if len(needed):
        wanted, matched = stock_days[first_needed:], bench_days[needed]
        carried = wanted != matched
        if carried.any() and (_carried(matched[carried], wanted[carried]) > MAX_CARRY_SESSIONS).any():
            raise ValueError("Benchmark history is too stale for the relative-strength window.")
    return positions


def align_benchmark(stock, bench):
    """Return benchmark rows matched to each stock date without looking ahead."""
    positions = _positions(stock, bench)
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
    matched = _days(bench.index)[_positions(stock, bench).clip(min=0)]
    return {"current": _window(stock, matched),
            "prior": _window(stock.iloc[:-PRIOR_OFFSET], matched[:-PRIOR_OFFSET])}


def compute(stock, bench, atr_threshold=0.015):
    if stock is None or bench is None or len(bench) == 0:
        return None
    if len(stock) < 50:
        return tactical.compute(stock, bench, atr_threshold)
    try:
        positions = _positions(stock, bench)
    except (ValueError, KeyError, TypeError, IndexError):
        return None
    aligned = bench.iloc[positions.clip(min=0)].copy()
    aligned.index = stock.index
    state = tactical.compute(stock, aligned, atr_threshold)
    if state:
        state = dict(state)
        state["market_regime"] = tactical.market_regime(bench.iloc[:positions[-1] + 1])
        state["rs_alignment_version"] = VERSION
    return state


def replay(histories, benchmark, **kwargs):
    """Run ``backtest_runner.replay`` with this adapter under its own identity."""
    import backtest_runner

    if "compute" in kwargs:
        raise ValueError("This replay fixes its own compute function.")

    def run(stock, bench):
        state = compute(stock, bench)
        if not state:
            raise ValueError("Date-aligned replay could not compute a session.")
        return tactical.apply_extension_execution_overlay(state)

    report = backtest_runner.replay(histories, benchmark, compute=run, **kwargs)
    name = Path(__file__).name
    source = Path(__file__).read_text()
    report["frozen_sources"][name] = source
    report["code_sha256"][name] = hashlib.sha256(source.encode()).hexdigest()
    report["rs_alignment_version"] = VERSION
    report["replay_id"] = REPLAY_ID
    report["as_of_convention"] = CONVENTION
    for version, manifest in report["strategy_manifests"].items():
        manifest.pop("strategy_id", None)
        manifest["label"] = f"{manifest.get('label', version)} ({VERSION})"
        manifest["replay_id"] = REPLAY_ID
        manifest["as_of_convention"] = CONVENTION
        manifest["rs_alignment_version"] = VERSION
        manifest["source_sha256"] = report["code_sha256"]
        manifest["strategy_id"] = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    return report
