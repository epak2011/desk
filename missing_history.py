"""Missing-history guard for live decisions.

``tactical.compute`` sets ``ma200`` to the current price when fewer than 200
bars exist. This guard wraps ``date_aligned_rs.compute`` and withholds the
decision in that case. With 200 to 249 bars the engine's action is kept and
the 200-day slope is marked unavailable.

Engine imports are deferred so the API can use the contract helpers.
"""
from __future__ import annotations

import math
from collections.abc import Mapping

VERSION = "missing-history-v2"
ACTION = "insufficient_history"
LABEL = "Not enough price history"
REQUIRED_BARS = 200
SLOPE_BARS = 250
NO_TRIGGER = "No entry or exit levels until 200 daily bars are available."
NEXT_STEP = "A decision becomes available once 200 daily bars have been collected."
RESEARCH_LABEL = "AI research narrative withheld"
RESEARCH_LIMIT = ("AI research reports combine company analysis with technical timing and trade calls, and those "
                  "parts cannot be separated reliably. The narrative is hidden and no new report is generated while "
                  "price history is short. Company facts and fundamentals do not depend on price history.")
# Provider-supplied readings only. Growth and margins are fractions; debt_to_equity is a percent.
FUNDAMENTAL_FIELDS = ("revenue_growth", "earnings_growth", "gross_margins", "operating_margins", "profit_margins",
                      "trailing_pe", "forward_pe", "peg", "ev_ebitda", "debt_to_equity")

CONTEXT_FIELDS = ("price", "change", "ma20", "ma50", "ma100", "rsi14", "vol_ratio", "avg_vol_20d",
                  "rs", "rs_delta", "market_regime", "rs_alignment_version")
HISTORY_FIELDS = ("version", "status", "label", "available_bars", "required_bars", "missing",
                  "ma200_slope_status", "ma200_slope", "ma200_slope_required_bars", "message",
                  "first_bar", "last_bar", "range_high", "range_low")


def _map(value):
    return value if isinstance(value, Mapping) else {}


def _finite(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _average(prices, bars):
    return _finite(prices.iloc[-bars:].mean()) if len(prices) >= bars else None


def _label(index):
    try:
        return index.date().isoformat()
    except (AttributeError, ValueError):
        return None


def describe(stock):
    import tactical
    prices = stock["Close"]
    bars = len(prices)
    enough = bars >= REQUIRED_BARS
    slope = _finite(tactical._ma_slope(prices, 200, 50)) if bars >= SLOPE_BARS else None
    if not enough:
        message = (f"Only {bars} of {REQUIRED_BARS} daily bars are available, so the 200-day average "
                   "cannot be calculated and no decision is issued.")
    elif slope is None:
        message = (f"The 200-day average slope is unavailable with {bars} of {SLOPE_BARS} daily bars. "
                   "The decision uses the existing rules for this amount of history.")
    else:
        message = None
    return {
        "version": VERSION,
        "status": "complete" if enough else "insufficient",
        "label": None if enough else LABEL,
        "available_bars": bars,
        "required_bars": REQUIRED_BARS,
        "missing": [] if enough else ["ma200"],
        "ma200_slope_status": "available" if slope is not None else "unavailable",
        "ma200_slope": slope,
        "ma200_slope_required_bars": SLOPE_BARS,
        "message": message,
        "first_bar": _label(prices.index[0]),
        "last_bar": _label(prices.index[-1]),
        "range_high": _finite(prices.max()),
        "range_low": _finite(prices.min()),
    }


def _context(stock, bench):
    import date_aligned_rs
    import tactical
    prices = stock["Close"]
    bars = len(prices)
    price = float(prices.iloc[-1])
    context = {
        "price": price,
        "change": float((price / prices.iloc[-2] - 1) * 100) if bars >= 2 else None,
        "ma20": _average(prices, 20), "ma50": _average(prices, 50), "ma100": _average(prices, 100),
        "rsi14": _finite(tactical._rsi(prices)) if bars > 14 else None,
        "vol_ratio": None, "avg_vol_20d": None, "rs": None, "rs_delta": None,
        "market_regime": "unknown", "rs_alignment_version": date_aligned_rs.VERSION,
    }
    if "Volume" in stock and bars >= 20:
        average = _finite(stock["Volume"].iloc[-20:].mean())
        context["avg_vol_20d"] = average
        if average:
            context["vol_ratio"] = _finite(stock["Volume"].iloc[-1] / average)
    if bench is not None and len(bench):
        try:
            positions = date_aligned_rs._positions(stock, bench)
        except (ValueError, KeyError, TypeError, IndexError):
            return context
        context["market_regime"] = tactical.market_regime(bench.iloc[:positions[-1] + 1])
        if bars >= 60:
            aligned = date_aligned_rs.align_benchmark(stock, bench)
            context["rs"] = _finite(tactical.relative_strength(stock, aligned))
            if bars >= 70:
                prior = _finite(tactical.relative_strength(stock.iloc[:-10], aligned.iloc[:-10]))
                if context["rs"] is not None and prior is not None:
                    context["rs_delta"] = context["rs"] - prior
    return context


def is_insufficient(state):
    state = _map(state)
    receipt = _map(state.get("decision_receipt"))
    return any(str(item.get("action") or "").lower() == ACTION
               or _map(item.get("history")).get("status") == "insufficient" for item in (state, receipt))


def enforce(state):
    """Strip every decision field from an insufficient-history state."""
    if not is_insufficient(state):
        return state
    history = dict(_map(state.get("history")) or _map(_map(state.get("decision_receipt")).get("history")))
    history.update(status="insufficient", label=LABEL)
    message = history.get("message") or f"Fewer than {REQUIRED_BARS} daily bars are available, so no decision is issued."
    history["message"] = message
    return {
        **{key: state.get(key) for key in CONTEXT_FIELDS},
        "action": ACTION,
        "state": ACTION,
        "entry_status": LABEL,
        "ma200": None,
        "trigger": None,
        "trigger_fired": False,
        "trigger_summary": NO_TRIGGER,
        "setup_score": None,
        "entry": None, "stop": None, "t1": None, "t2": None, "reward_risk": None,
        "entry_size": None,
        "is_accumulation_eligible": False,
        "primary_risk": message,
        "matrix_reason": message,
        "decision_confidence": "Unavailable",
        "history": history,
    }


def compute(stock, bench, atr_threshold=0.015, *, engine=None):
    import date_aligned_rs
    engine = engine or date_aligned_rs.compute
    if stock is None or len(stock) == 0 or bench is None or len(bench) == 0:
        return None
    if len(stock) < REQUIRED_BARS:
        try:
            days = date_aligned_rs._days(stock.index)
            price = _finite(stock["Close"].iloc[-1])
        except (ValueError, KeyError, TypeError, IndexError):
            return None
        # The bar count is only meaningful for distinct, ordered sessions.
        if price is None or days.has_duplicates or not days.is_monotonic_increasing:
            return None
        return enforce({**_context(stock, bench), "action": ACTION, "history": describe(stock)})
    state = engine(stock, bench, atr_threshold)
    if not state:
        return state
    return {**state, "history": describe(stock)}


def public_history(history):
    history = _map(history)
    return {key: history.get(key) for key in HISTORY_FIELDS} if history else None


def attach(receipt, state):
    """Add history metadata to a receipt and enforce the guard on it."""
    history = public_history(_map(state).get("history"))
    if history is None and not is_insufficient(state):
        return receipt
    receipt = {**receipt, "history": history or {"status": "insufficient", "label": LABEL}}
    return enforce_receipt(receipt)


def enforce_receipt(receipt):
    if not is_insufficient(receipt):
        return receipt
    history = dict(_map(receipt.get("history")))
    history.update(status="insufficient", label=LABEL)
    message = history.get("message") or f"Fewer than {REQUIRED_BARS} daily bars are available, so no decision is issued."
    history["message"] = message
    trust = dict(_map(receipt.get("data_trust")))
    reasons = list(trust.get("blocked_reasons") or [])
    if "Required trend history is incomplete." not in reasons:
        reasons.append("Required trend history is incomplete.")
    trust.update(status="blocked", executable=False, blocked_reasons=reasons, degraded_reasons=[])
    snapshot = dict(_map(receipt.get("input_snapshot")))
    if snapshot:
        inputs = dict(_map(snapshot.get("inputs")))
        inputs.update({key: None for key in ("ma200", "setup_score", "reward_risk", "tech_delta",
                                              "entry_trigger_fired", "entry_level_held") if key in inputs})
        inputs.pop("entry_event", None)
        inputs.pop("entry_experiment", None)
        snapshot.update(action=ACTION, state=ACTION, inputs=inputs)
    out = {**receipt, "action": ACTION, "history": history, "setup_score": None, "entry_size": None,
           "confidence": "Unavailable", "setup_stage": LABEL, "top_factors": [message], "primary_risk": message,
           "trigger": {"text": NO_TRIGGER, "price": None}, "invalidation": {"text": "", "price": None},
           "data_trust": trust, "change_summary": [], "invariant_issues": [],
           "attribution": {"final_action": ACTION, "base_action": None, "decisive_step": None,
                           "steps": [], "active_gates": [ACTION]}}
    if snapshot:
        out["input_snapshot"] = snapshot
    return out


def enforce_rule(rule):
    """Apply the guard to a saved rule output."""
    if not is_insufficient(rule):
        return rule
    out = enforce(rule)
    receipt = _map(rule.get("decision_receipt"))
    if receipt:
        out["decision_receipt"] = enforce_receipt({**receipt, "history": receipt.get("history") or out["history"]})
    return out


def provider_facts(report, market):
    """Merge provider metadata, preferring the refreshed market profile."""
    facts = {}
    for source in (_map(_map(report).get("meta")), _map(_map(market).get("security_profile"))):
        facts.update({key: value for key, value in source.items() if value not in (None, "", [], {})})
    return facts


def company_overview(facts):
    """Only the provider's business summary qualifies; generated prose never does."""
    summary = _map(facts).get("long_business_summary")
    return summary.strip() or None if isinstance(summary, str) else None


def company_context(facts):
    return {
        "overview": company_overview(facts),
        "fundamentals": {key: value for key in FUNDAMENTAL_FIELDS
                         if not isinstance(facts.get(key), bool) and (value := _finite(facts.get(key))) is not None},
        "research_limit": RESEARCH_LIMIT,
    }
