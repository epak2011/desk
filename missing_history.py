"""Missing-history state for tickers with fewer than 200 bars.

``tactical.compute`` sets ``ma200`` to the current price when fewer than 200
bars exist, which lets the trend-history check in ``data_trust`` pass. This
adapter reports that the required history is missing and issues no entry or
exit decision. It is composed into current_analyze for the live worker and legacy interface.
"""
from __future__ import annotations

import tactical

VERSION = "missing-history-v1"
ACTION = "insufficient_history"
REQUIRED_BARS = 200


def _average(prices, bars):
    return float(prices.iloc[-bars:].mean()) if len(prices) >= bars else None


def compute(stock, bench, atr_threshold=0.015, *, engine=None):
    engine = engine or tactical.compute
    bars = 0 if stock is None else len(stock)
    if bars >= REQUIRED_BARS:
        state = engine(stock, bench, atr_threshold)
        if not state:
            return state
        return {**state, "history": {"version": VERSION, "status": "complete", "available_bars": bars,
                                     "required_bars": REQUIRED_BARS, "missing": []}}
    if bars == 0:
        return None
    prices = stock["Close"]
    reason = f"Only {bars} of {REQUIRED_BARS} daily bars are available, so the 200-day average cannot be computed."
    return {
        "action": ACTION,
        "state": ACTION,
        "entry_status": ACTION,
        "price": float(prices.iloc[-1]),
        "ma20": _average(prices, 20),
        "ma50": _average(prices, 50),
        "ma100": _average(prices, 100),
        "ma200": None,
        "market_regime": tactical.market_regime(bench) if bench is not None else None,
        "primary_risk": reason,
        "matrix_reason": reason,
        "trigger_summary": "No entry trigger until 200 daily bars are available.",
        "decision_confidence": "Unavailable · insufficient history",
        "history": {"version": VERSION, "status": "insufficient", "available_bars": bars,
                    "required_bars": REQUIRED_BARS, "missing": ["ma200"]},
    }
