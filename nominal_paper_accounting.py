"""Forward-paper accounting on nominal (as-traded) prices.

Yahoo's ``auto_adjust=False`` history is still adjusted for later splits. The
frozen ``forward_paper.advance`` expects the prices that actually traded on each
session and applies each split itself. This version undoes the provider's split
adjustment before calling that ledger step. It only runs under its own protocol
and refuses ledgers recorded by any other accounting version.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

import pandas as pd

import forward_paper

VERSION = "nominal-split-accounting-v1"
SOURCES = ("nominal_paper_accounting.py", "scripts/run_nominal_forward_paper.py",
           "forward_paper.py", "tactical.py", "position_policy.py")
EVIDENCE_LABEL = "Separately versioned forward-paper ledger with corrected nominal split accounting"
SIGNAL_ENGINE = {
    "id": "tactical-legacy-positional-rs",
    "implementation": "tactical.apply_extension_execution_overlay(tactical.compute(stock, SPY))",
    "relative_strength": "positional bar alignment from frozen tactical.py",
    "current_app_parity": False,
}
BAR_FIELDS = ("Open", "Close", "Dividends", "Stock Splits")
RAW_FIELDS = ("Open", "High", "Low", "Close", "Volume", "Dividends", "Stock Splits")


def nominal_prices(provider):
    """Restore as-traded prices, dividends and volume from split-adjusted history."""
    frame = provider.copy().sort_index()
    if not set(RAW_FIELDS) <= set(frame.columns):
        raise ValueError("Provider OHLCV, dividends and splits are required.")
    frame[list(RAW_FIELDS)] = frame[list(RAW_FIELDS)].apply(pd.to_numeric, errors="raise")
    if not frame[list(RAW_FIELDS)].map(math.isfinite).all().all():
        raise ValueError("Missing or non-finite provider input.")
    if (frame["Stock Splits"] < 0).any() or (frame["Dividends"] < 0).any():
        raise ValueError("Invalid corporate action.")
    split = frame["Stock Splits"].replace(0.0, 1.0)
    later = split.iloc[::-1].cumprod().iloc[::-1] / split
    for column in ("Open", "High", "Low", "Close", "Dividends"):
        frame[column] = frame[column] * later
    frame["Volume"] = frame["Volume"] / later
    frame["later_split_factor"] = later
    return frame


def _require_version(spec):
    if spec.get("accounting_version") != VERSION:
        raise ValueError(f"Protocol does not use {VERSION} accounting.")


def verify(spec, root):
    _require_version(spec)
    if spec.get("signal_engine") != SIGNAL_ENGINE:
        raise ValueError(f"Protocol must declare signal engine {SIGNAL_ENGINE['id']}.")
    missing = set(SOURCES) - set(spec.get("source_sha256") or {})
    if missing:
        raise ValueError("Protocol does not freeze: " + ", ".join(sorted(missing)))
    forward_paper.verify(spec, root)


def draft_protocol(previous, root, *, registered_at, starts_on):
    """Build a new registration. The previous protocol and its ledger stay as they are."""
    spec = {key: value for key, value in previous.items()
            if key not in {"protocol_id", "source_sha256", "change_reason", "prior_protocol_preserved"}}
    spec.update(
        version=f"{previous['version']}+{VERSION}",
        accounting_version=VERSION,
        signal_engine=dict(SIGNAL_ENGINE),
        registered_at=registered_at,
        starts_on=starts_on,
        prior_protocol_preserved=previous["protocol_id"],
        change_reason="Restore as-traded prices before split accounting. Earlier outcomes are not restated.",
        source_sha256={name: hashlib.sha256((Path(root) / name).read_bytes()).hexdigest() for name in SOURCES},
    )
    spec["protocol_id"] = forward_paper.identity(spec)
    return spec


def _bar(frame, session, fields=BAR_FIELDS):
    row = frame.loc[session]
    return {key: float(row[key]) for key in fields}


def catch_up(spec, provider, signals, days, *, recorded_at, through=None):
    """Return the new ledger days for every session after the recorded ledger.

    ``provider`` holds split-adjusted histories that extend through the latest
    session the provider has published, so every later split is visible.
    """
    _require_version(spec)
    for day in days:
        if day.get("accounting_version") != VERSION:
            raise ValueError("Existing ledger uses different accounting and will not be continued or relabeled.")
    raw = {symbol: nominal_prices(frame) for symbol, frame in provider.items()}
    sessions = raw["SPY"].loc[spec["starts_on"]:through].index
    for symbol, frame in raw.items():
        if not sessions.isin(frame.index).all():
            raise ValueError("Incomplete declared universe: " + symbol)
    cost = spec["cost_bps_per_side"]
    prior = days[-1] if days else None
    created = []
    for session in sessions:
        stamp = str(session.date())
        if prior and stamp <= prior["session"]:
            continue
        initial = prior is None
        cash = raw["SGOV"]
        i = cash.index.get_loc(session)
        bar = cash.loc[session]
        previous = float(cash.Close.iloc[i - 1]) if i > 0 and not initial else float(bar.Open)
        split = float(bar["Stock Splits"]) or 1.0
        cash_gap = (float(bar.Open) + float(bar.Dividends)) * split / previous if not initial else 1.0
        cash_day = float(bar.Close / bar.Open)
        common = dict(session=stamp, cash_gap=cash_gap, cash_day=cash_day, cost_bps=cost)

        def start(group, symbol):
            return prior[group][symbol] if prior else forward_paper.wallet()

        observed = signals.get(stamp, {})
        wallets = {s: forward_paper.advance(start("wallets", s), _bar(raw[s], session), observed.get(s), **common)
                   for s in spec["universe"]}
        passive = {s: forward_paper.advance(start("passive", s), _bar(raw[s], session), None,
                                            passive=True, initial=initial, **common) for s in spec["universe"]}
        indexes = {s: forward_paper.advance(start("indexes", s), _bar(raw[s], session), None,
                                            passive=True, initial=initial, **common) for s in ("SPY", "QQQ")}
        n = len(wallets)
        day = {
            "session": stamp, "recorded_at": recorded_at, "accounting_version": VERSION,
            "signal_engine_id": SIGNAL_ENGINE["id"],
            "wallets": wallets, "passive": passive, "indexes": indexes,
            "missing_observations": n - len(observed),
            "raw_bars": {s: _bar(frame, session, RAW_FIELDS) for s, frame in raw.items()},
            "cash_factors": {"overnight": cash_gap, "intraday": cash_day},
            "equity": {"strategy": sum(w["equity"] for w in wallets.values()) / n,
                       "same_universe": sum(w["equity"] for w in passive.values()) / n,
                       "SPY": indexes["SPY"]["equity"], "QQQ": indexes["QQQ"]["equity"],
                       "cash": (prior["equity"]["cash"] if prior else 1.0) * cash_gap * cash_day},
            "exposure": sum(w["equity"] * w["exposure"] for w in wallets.values()) / sum(w["equity"] for w in wallets.values()),
            "turnover": sum(w["turnover"] for w in wallets.values()) / n,
            "late_orders_skipped": sum(w.get("late_orders_skipped", 0) for w in wallets.values()),
        }
        created.append(day)
        prior = day
    return created


def summary(spec, days, *, missing_observations=0):
    _require_version(spec)
    report = forward_paper.summary(spec, days, missing_observations=missing_observations)
    report["accounting_version"] = VERSION
    report["evidence_label"] = EVIDENCE_LABEL
    report["signal_engine"] = dict(SIGNAL_ENGINE)
    return report
