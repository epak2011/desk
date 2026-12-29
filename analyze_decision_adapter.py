"""Shared versioned compute, overlay, and receipt adapter for Analyze."""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone

import analyze_contract
import decision_contract
import tactical

VERSION = analyze_contract.VERSION


def compute_state(history, benchmark):
    """Run the reference engine, preserving positional relative strength."""
    state = tactical.compute(history, benchmark)
    if not state:
        return state
    return tactical.apply_extension_execution_overlay(state) or state


def _number(value):
    try:
        if value is None:
            return None
        number = float(value)
        return None if number != number else number
    except (TypeError, ValueError):
        return None


def trigger_summary(state):
    trigger = state.get("trigger") if isinstance(state.get("trigger"), dict) else {}
    summary = trigger.get("detail") or trigger.get("summary") or state.get("trigger_summary")
    if summary:
        return str(summary)
    action = str(state.get("action") or "").strip().lower().replace("-", "_").replace(" ", "_")
    action = {"enter": "enter_now", "buy": "enter_now", "enter_long": "enter_now",
              "holdoff": "hold_off", "hold": "hold_off"}.get(action, action)
    price = _number(state.get("price") or state.get("last"))
    entry = _number(state.get("entry"))
    if action == "enter_now" and price is not None:
        return f"Enter long at market — ${price:,.2f}."
    if entry is not None:
        return f"Watch trigger near ${entry:,.2f}."
    return "Rules action recorded from scheduled market scan."


def build_receipt(ticker, state, history, benchmark, *, engine_version,
                  ticker_download=None, benchmark_download=None, captured_at=None,
                  clock=analyze_contract.HOSTED_CLOCK, evidence="worker_observation"):
    receipt = decision_contract.build_decision_receipt(
        ticker,
        {**state, "trigger_summary": trigger_summary(state)},
        engine_version=engine_version,
        captured_at=captured_at,
    )
    metadata = analyze_contract.build_metadata(
        ticker, state, history, benchmark,
        ticker_download=ticker_download, benchmark_download=benchmark_download,
        clock=clock, evidence=evidence,
    )
    receipt["analyze_contract"] = metadata
    if evidence == "historical_reconstruction":
        receipt["source"] = "historical_reconstruction"
    return seal(receipt)


def seal(receipt):
    identity = {key: value for key, value in receipt.items()
                if key not in {"captured_at", "receipt_id", "change_summary"}}
    identity = copy.deepcopy(identity)
    # Retrieval timestamps remain stored in the receipt. Exclude them here,
    # consistent with the existing exclusion of the top-level capture time.
    provenance = identity.get("analyze_contract", {}).get("provenance", {})
    for key in ("ticker", "benchmark"):
        series = provenance.get(key)
        if isinstance(series, dict):
            series.pop("downloaded_at", None)
            series.pop("download_started_at", None)
    receipt["receipt_id"] = hashlib.sha256(
        json.dumps(identity, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]
    return receipt


def replay_completed_close(ticker, history, benchmark, *, as_of, engine_version="rules-2026.08-d"):
    """Reconstruct a decision from bars completed by an explicit research cutoff.

    The result is not a saved historical receipt and is never written to storage.
    """
    if as_of is None:
        raise ValueError("An explicit research cutoff is required.")
    cutoff = analyze_contract.utc(as_of)

    def completed(frame, symbol):
        if frame is None:
            raise ValueError(f"No historical bars supplied for {symbol}.")
        keep = []
        for index, value in enumerate(frame.index):
            try:
                _, session = analyze_contract.bar_date(value, symbol)
            except (TypeError, ValueError, AttributeError) as exc:
                raise ValueError(f"Invalid historical bar timestamp for {symbol}.") from exc
            bounds = analyze_contract._bounds(analyze_contract._market(symbol), session)
            if bounds is None:
                raise ValueError(f"Unknown trading session for {symbol}: {session}.")
            if bounds[1] <= cutoff:
                keep.append(index)
        return frame.iloc[keep].copy()

    stock = completed(history, ticker)
    bench = completed(benchmark, "SPY")
    if stock.empty or bench.empty:
        raise ValueError("No completed historical bars are available at the research cutoff.")
    state = compute_state(stock, bench)
    if not state:
        raise RuntimeError(f"Rule engine could not compute {ticker}")
    state = dict(state)
    state["price"] = float(stock["Close"].iloc[-1])
    trigger = state.get("trigger") or {}
    if isinstance(trigger, dict):
        state["trigger_summary"] = trigger.get("summary")
    receipt = build_receipt(
        ticker, state, stock, bench, engine_version=engine_version,
        captured_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        clock=analyze_contract.RESEARCH_CLOCK, evidence="historical_reconstruction",
    )
    provenance = receipt["analyze_contract"]["provenance"]
    provenance["research_cutoff"] = cutoff.isoformat()
    for key in ("ticker", "benchmark"):
        provenance[key]["bar_state"] = "completed"
    return {"state": state, "receipt": seal(receipt)}
