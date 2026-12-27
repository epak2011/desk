"""Fixed entry-only historical validation of the shared Analyze adapter.

Research only. Raw provider files stay outside the repository.
"""
from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import io
import json
import math
import pickle
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import analyze_contract
import analyze_decision_adapter as adapter
import decision_contract
import tactical
import validation_backtest as vb

CAPITAL = 10000.0
HORIZONS = (63, 252)
ENTRY = {"enter", "enter_now", "accumulate"}
KNOWN = ENTRY | {"hold", "watch", "hold_off", "avoid"}
SOURCES = (
    "analyze_decision_adapter.py", "analyze_contract.py", "tactical.py",
    "decision_contract.py", "position_policy.py", "validation_backtest.py",
    "backtest_runner.py", "scripts/analyze_entry_validation.py",
    "scripts/download_validation_inputs.py", "docs/analyze-historical-validation-v1.md",
)
POLICY = {
    "name": "analyze-entry-only-v1",
    "capital_usd": CAPITAL,
    "account_units": "Each independent single-stock account is entirely its $10,000 sleeve.",
    "years": [2021, 2022, 2023, 2024, 2025],
    "horizons_sessions": list(HORIZONS),
    "origin": "First XNYS session of each month; first decision uses the preceding completed session.",
    "endpoint": "Close of session origin + horizon - 1, counting origin as session 1. Terminal mark, not a sale.",
    "entry_labels": sorted(ENTRY),
    "entry_rule": "Buy at the next observed open after the first post-overlay entry label. No additional invalidation gate, deadline, trim, stop, or reentry.",
    "control": "Buy the same stock at the origin open and hold to the same endpoint.",
    "input_window": "Inclusive [decision day minus two calendar years, decision day].",
    "signal_prices": "Adjusted OHLC rescaled to decision-day nominal close; volume restored to decision-day split units.",
    "minimum_bars": 50,
    "accounting": "Fractional shares. Before the open, apply splits and credit ex-date dividends to previously held shares. Dividends remain cash.",
    "cash_yield": 0, "commissions": 0, "slippage": 0, "taxes": 0,
    "same_tolerance_pp": 0.01,
    "material_gap_pp": 1.0,
    "primary_aggregation": "Equal average of paired monthly gaps within stock/year/horizon; then equal average of available years within stock; classify each stock once.",
    "annual_aggregation": "Classify each stock by its equal average of paired monthly gaps in that origin year and horizon.",
    "missing_data": "Invalid source files exclude that stock. Fewer than 50 origin bars or any missing required input/holding session blocks both arms. No interpolation or replacement fill.",
    "engine": "Original unaccelerated analyze_decision_adapter.compute_state; no replacement level detection.",
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def clean(value):
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(float(value)) else None
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    return value


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(clean(value), indent=2, allow_nan=False) + "\n")


def write_csv(path, rows, columns=None):
    frame = rows if isinstance(rows, pd.DataFrame) else pd.DataFrame(rows, columns=columns)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".gz":
        data = frame.to_csv(index=False, float_format="%.10g").encode()
        with path.open("wb") as raw:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as out:
                out.write(data)
    else:
        frame.to_csv(path, index=False, float_format="%.10g")


def daystr(day):
    return str(pd.Timestamp(day).date())


def calendar():
    return pd.DatetimeIndex(
        analyze_contract._calendar().sessions_in_range("2018-01-01", "2026-12-31").values
    )


def origins(cal):
    result = []
    for year in POLICY["years"]:
        for month in range(1, 13):
            days = cal[(cal.year == year) & (cal.month == month)]
            o = int(cal.get_loc(days[0]))
            for h in HORIZONS:
                end = o + h - 1
                result.append({
                    "origin": daystr(cal[o]), "decision": daystr(cal[o - 1]),
                    "year": year, "horizon": h, "o": o, "end": end,
                    "endpoint": daystr(cal[end]),
                    "mature": bool(cal[end] <= pd.Timestamp("2025-12-31")),
                })
    return result


def action_key(value):
    return str(value or "").strip().lower().replace("-", "_").replace(" ", "_")


def read_provider(path):
    frame = vb.load_provider(path)
    if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.tz is not None:
        raise ValueError("Provider dates must be timezone-naive daily dates")
    if frame.index.has_duplicates:
        raise ValueError("Duplicate provider dates")
    if not frame.index.is_monotonic_increasing:
        raise ValueError("Unsorted provider dates")
    if frame.empty:
        raise ValueError("Empty provider history")
    return frame


def validate_provider(frame, cal):
    nominal, adjusted = vb.prepare_frame(frame)
    extra = frame.index.difference(cal)
    if len(extra):
        raise ValueError("Provider dates outside XNYS calendar: " + ",".join(daystr(d) for d in extra[:5]))
    previous = frame.Close.shift(1)
    if (frame.Dividends.iloc[1:] >= previous.iloc[1:]).any():
        raise ValueError("Dividend is not smaller than previous close")
    actual = frame["Adj Close"] / frame["Adj Close"].shift(1)
    expected = frame.Close / (previous - frame.Dividends)
    error = (actual / expected - 1).abs().iloc[1:]
    maximum = float(error.max()) if len(error) else 0.0
    if not math.isfinite(maximum) or maximum > 1e-4:
        raise ValueError(f"Adjusted returns do not reconcile with dividends: {maximum}")
    missing = cal[(cal >= frame.index.min()) & (cal <= pd.Timestamp("2025-12-31"))].difference(frame.index)
    return nominal, adjusted, {
        "first": daystr(frame.index.min()), "last": daystr(frame.index.max()),
        "rows": len(frame), "missing_sessions": [daystr(d) for d in missing],
        "split_events": [{"date": daystr(d), "ratio": float(v)}
                         for d, v in frame["Stock Splits"].items() if v != 0],
        "dividend_events": int((frame.Dividends > 0).sum()),
        "max_adjustment_relative_error": maximum,
    }


def source_hashes():
    return {name: sha(ROOT / name) for name in SOURCES}


def freeze(download, universe_path, out):
    out.mkdir(parents=True, exist_ok=True)
    universe = json.loads(universe_path.read_text())
    manifest = json.loads((download / "manifest.json").read_text())
    cal = calendar()
    failed = {r["ticker"]: r["reason"] for r in manifest.get("failed", [])}
    symbols = {}
    for symbol in sorted(set(universe["universe"]) | {"SPY", "QQQ"}):
        path = download / "provider" / f"{symbol}.csv"
        record = {"identity": symbol, "status": "blocked"}
        if symbol not in manifest["files"] or not path.exists():
            record["reason"] = failed.get(symbol, "Provider file unavailable")
        else:
            digest = sha(path)
            if digest != manifest["files"][symbol]["sha256"]:
                raise ValueError("Download digest mismatch: " + symbol)
            record["sha256"] = digest
            try:
                _, _, coverage = validate_provider(read_provider(path), cal)
                record.update(coverage)
                record["status"] = "valid"
            except (ValueError, KeyError) as exc:
                record["reason"] = str(exc)
        symbols[symbol] = record
    for bench in ("SPY", "QQQ"):
        b = symbols[bench]
        if b["status"] != "valid" or b["missing_sessions"] or b["first"] > "2018-12-31":
            raise ValueError("Required benchmark coverage unavailable: " + bench)
    schedule = origins(cal)
    frozen = {
        "frozen_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "base_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "vintage": "New free-provider download; not an exact replication of the archived November 2026 vintage.",
        "download": {k: v for k, v in manifest.items() if k not in {"files", "failed"}},
        "universe_sha256": sha(universe_path),
        "requested_stocks": len(universe["universe"]),
        "valid_stocks": sum(symbols[s]["status"] == "valid" for s in universe["universe"]),
        "policy": POLICY,
        "source_sha256": source_hashes(),
        "versions": {"python": sys.version.split()[0], "pandas": pd.__version__, "numpy": np.__version__},
        "calendar": {
            "name": "XNYS",
            "mature_origins": {str(h): sum(r["mature"] and r["horizon"] == h for r in schedule) for h in HORIZONS},
            "immature_origins": [{k: r[k] for k in ("origin", "horizon", "endpoint")} for r in schedule if not r["mature"]],
        },
        "symbols": symbols,
    }
    write_json(out / "frozen-manifest.json", frozen)
    return frozen


class Series:
    def __init__(self, symbol, frame, cal):
        self.symbol = symbol
        self.provider = frame
        self.nominal, self.adjusted = vb.prepare_frame(frame)
        self.cal = cal
        n = self.nominal.reindex(cal)
        p = frame.reindex(cal)
        self.present = cal.isin(frame.index)
        self.open = n.Open.to_numpy(float)
        self.close = n.Close.to_numpy(float)
        self.div = n.Dividends.fillna(0).to_numpy(float)
        self.split = n["Stock Splits"].fillna(0).replace(0, 1).to_numpy(float)
        self.popen = p.Open.to_numpy(float)
        self.pclose = p.Close.to_numpy(float)
        self.pdiv = p.Dividends.fillna(0).to_numpy(float)
        self.cum_split = np.cumprod(self.split)
        # Cumulative dividends in units of the initial share, useful for vectorized paths.
        self.cum_div = np.cumsum(self.cum_split * self.div)

    def window(self, day, full=False):
        day = pd.Timestamp(day)
        if day not in self.nominal.index:
            raise ValueError(f"Missing decision bar: {self.symbol}/{daystr(day)}")
        end = int(self.nominal.index.searchsorted(day, side="right"))
        start = 0 if full else int(self.nominal.index.searchsorted(day - pd.DateOffset(years=2), side="left"))
        return vb.historical_prefix(self.nominal.iloc[start:end], self.adjusted.iloc[start:end], day)


def load_series(download, symbol, cal):
    return Series(symbol, read_provider(Path(download) / "provider" / f"{symbol}.csv"), cal)


def find_entry(origin, horizon, signal):
    """Return first executable fill index and the observed decision sequence."""
    observed = []
    for fill in range(origin, origin + horizon):
        decision = fill - 1
        state = signal(decision)
        action = action_key(state.get("action")) if state else ""
        observed.append((decision, action or "unavailable"))
        if action not in KNOWN:
            return None, observed, f"unavailable_signal:{action or 'empty'}"
        if action in ENTRY:
            return fill, observed, None
    return None, observed, None


def account(series, origin, end, fill, trace=False):
    """Nominal-share accounting for one purchase followed by holding."""
    length = end - origin + 1
    equity = np.full(length, CAPITAL, dtype=float)
    cash = np.full(length, CAPITAL, dtype=float)
    shares = np.zeros(length, dtype=float)
    events = []
    if fill is not None:
        if not origin <= fill <= end:
            raise ValueError("Fill outside origin-relative window")
        price = float(series.open[fill])
        if not math.isfinite(price) or price <= 0:
            raise ValueError("Missing executable open")
        initial = CAPITAL / price
        idx = np.arange(fill, end + 1)
        sh = initial * series.cum_split[idx] / series.cum_split[fill]
        dividends = initial * (series.cum_div[idx] - series.cum_div[fill]) / series.cum_split[fill]
        shares[fill - origin:] = sh
        cash[fill - origin:] = dividends
        equity[fill - origin:] = dividends + sh * series.close[idx]
        if trace:
            events.append({"date": daystr(series.cal[fill]), "event": "buy", "price": price,
                           "quantity": initial, "cash_change": -CAPITAL, "cash": 0.0,
                           "shares": initial, "equity": initial * price})
            for j, t in enumerate(idx[1:], start=1):
                if series.split[t] != 1:
                    events.append({"date": daystr(series.cal[t]), "event": "split",
                                   "price": None, "quantity": float(series.split[t]),
                                   "cash_change": 0.0, "cash": float(dividends[j - 1]),
                                   "shares": float(sh[j]), "equity": None})
                if series.div[t] > 0:
                    amount = float(sh[j] * series.div[t])
                    events.append({"date": daystr(series.cal[t]), "event": "dividend",
                                   "price": float(series.div[t]), "quantity": float(sh[j]),
                                   "cash_change": amount, "cash": float(dividends[j]),
                                   "shares": float(sh[j]), "equity": None})
    if not np.isfinite(equity).all() or (cash < -1e-7).any() or (shares < 0).any():
        raise ValueError("Invalid account path")
    independent = independent_terminal(series, end, fill)
    terminal = float(equity[-1])
    if not math.isclose(terminal, independent, rel_tol=1e-9, abs_tol=1e-6):
        raise AssertionError(f"Accounting mismatch: {series.symbol}: {terminal} != {independent}")
    if trace:
        events.append({"date": daystr(series.cal[end]), "event": "terminal_mark",
                       "price": float(series.close[end]), "quantity": float(shares[-1]),
                       "cash_change": 0.0, "cash": float(cash[-1]),
                       "shares": float(shares[-1]), "equity": terminal})
    peaks = np.maximum.accumulate(np.r_[CAPITAL, equity])[1:]
    return {
        "terminal": terminal, "cash": float(cash[-1]), "shares": float(shares[-1]),
        "return_pct": (terminal / CAPITAL - 1) * 100,
        "max_drawdown_pct": float(np.min(equity / peaks - 1) * 100),
        "independent_error": abs(terminal - independent), "events": events,
    }


def independent_terminal(series, end, fill):
    """Reconstruct wealth directly in provider split-normalized units."""
    if fill is None:
        return CAPITAL
    units = CAPITAL / float(series.popen[fill])
    return units * (float(series.pclose[end]) + float(np.sum(series.pdiv[fill + 1:end + 1])))


def control_at_open(series, origin, fill):
    """Immediate-control wealth at a later open, including dividends already credited."""
    units = CAPITAL / float(series.popen[origin])
    return units * (float(series.popen[fill]) + float(np.sum(series.pdiv[origin + 1:fill + 1])))


def window_problem(series, bench, row):
    o, end = row["o"], row["end"]
    decision = series.cal[o - 1]
    start = decision - pd.DateOffset(years=2)
    left = int(series.cal.searchsorted(start))
    if not series.present[o - 1]:
        if decision < series.provider.index.min():
            return "not_listed_or_no_history_at_origin"
        return "missing_origin_decision_bar"
    count = int(series.present[left:o].sum())
    if count < 50:
        return "fewer_than_50_origin_bars"
    first = max(left, int(series.cal.searchsorted(series.provider.index.min())))
    if not series.present[first:o].all():
        return "missing_input_session"
    if not series.present[o:end + 1].all():
        return "missing_holding_session"
    if not bench.present[left:end + 1].all():
        return "missing_benchmark_session"
    return None


G = {}


def init_worker(download):
    cal = calendar()
    G.update(download=str(download), cal=cal, bench=load_series(download, "SPY", cal))


def compact(state):
    if not state:
        return {"action": "unavailable"}
    result = {"action": action_key(state.get("action")), "entry_size": state.get("entry_size")}
    for key in ("price", "entry", "stop", "ma50", "ma200", "setup_score"):
        value = state.get(key)
        result[key] = float(value) if value is not None and math.isfinite(float(value)) else None
    return result


def run_stock(task):
    symbol, frozen_symbol, cache_dir, identity = task
    cache_path = Path(cache_dir) / f"{symbol}.pickle"
    if cache_path.exists():
        with cache_path.open("rb") as f:
            saved = pickle.load(f)
        if saved.get("identity") == identity:
            return saved
    cal, bench = G["cal"], G["bench"]
    schedule = [r for r in origins(cal) if r["mature"]]
    rows, ledger, signals = [], [], {}
    series = None
    if frozen_symbol["status"] == "valid":
        path = Path(G["download"]) / "provider" / f"{symbol}.csv"
        if sha(path) != frozen_symbol["sha256"]:
            raise ValueError("Frozen input changed: " + symbol)
        series = load_series(G["download"], symbol, cal)

    def signal(i):
        if i not in signals:
            day = cal[i]
            signals[i] = compact(adapter.compute_state(series.window(day), bench.window(day)))
        return signals[i]

    searches = {}
    for r in schedule:
        o, end, h = r["o"], r["end"], r["horizon"]
        base = {"ticker": symbol, "origin": r["origin"], "year": r["year"], "horizon": h,
                "endpoint": r["endpoint"], "status": "blocked", "reason": ""}
        problem = ("source_unavailable: " + frozen_symbol.get("reason", "")) if series is None else window_problem(series, bench, r)
        if problem:
            base["reason"] = problem
            rows.append(base)
            continue
        fill, observed, problem = find_entry(o, h, signal)
        searches[r["origin"]] = True
        if problem:
            base["reason"] = problem
            rows.append(base)
            continue
        rules = account(series, o, end, fill, trace=True)
        control = account(series, o, end, o, trace=True)
        wait = h if fill is None else fill - o
        if fill is None:
            waiting_return = control["return_pct"]
            price_difference = None
        else:
            waiting_return = (control_at_open(series, o, fill) / CAPITAL - 1) * 100
            comparable = float(series.open[fill] * series.cum_split[fill] / series.cum_split[o])
            price_difference = (comparable / float(series.open[o]) - 1) * 100
        state = signals[fill - 1] if fill is not None else {}
        gap_below_stop = None
        if fill is not None and state.get("stop") is not None:
            adjusted_stop = state["stop"] * series.cum_split[fill - 1] / series.cum_split[fill]
            gap_below_stop = bool(series.open[fill] <= adjusted_stop)
        base.update({
            "status": "scored",
            "origin_action": signals[o - 1]["action"],
            "entry_action": state.get("action"),
            "entry_size": state.get("entry_size"),
            "signal_date": daystr(cal[fill - 1]) if fill is not None else None,
            "fill_date": daystr(cal[fill]) if fill is not None else None,
            "never_bought": fill is None,
            "waiting_sessions": wait,
            "waiting_cash_fraction": wait / h,
            "control_return_during_wait_pct": waiting_return,
            "entry_price_difference_pct": price_difference,
            "fill_at_or_below_signal_stop": gap_below_stop,
            "rules_terminal": rules["terminal"], "control_terminal": control["terminal"],
            "rules_cash": rules["cash"], "control_cash": control["cash"],
            "rules_shares": rules["shares"], "control_shares": control["shares"],
            "rules_return_pct": rules["return_pct"], "control_return_pct": control["return_pct"],
            "gap_pp": rules["return_pct"] - control["return_pct"],
            "rules_max_drawdown_pct": rules["max_drawdown_pct"],
            "control_max_drawdown_pct": control["max_drawdown_pct"],
            "accounting_error": max(rules["independent_error"], control["independent_error"]),
        })
        rows.append(base)
        for arm, result in (("rules", rules), ("immediate", control)):
            for event in result["events"]:
                ledger.append({
                    "ticker": symbol, "origin": r["origin"], "horizon": h, "arm": arm,
                    "signal_date": (base["signal_date"] if arm == "rules" else r["decision"]) if event["event"] == "buy" else None,
                    "action": (base["entry_action"] if arm == "rules" else "immediate_control") if event["event"] == "buy" else None,
                    **event,
                })
    tape = [{"ticker": symbol, "date": daystr(cal[i]), **signals[i]} for i in sorted(signals)]
    saved = {"identity": identity, "ticker": symbol, "rows": rows, "ledger": ledger, "signals": tape}
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    temp = cache_path.with_suffix(".tmp")
    with temp.open("wb") as f:
        pickle.dump(saved, f)
    temp.replace(cache_path)
    return saved


def normalized(value):
    if isinstance(value, dict):
        return {str(k): normalized(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [normalized(v) for v in value]
    if isinstance(value, np.generic):
        return normalized(value.item())
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return round(value, 8)
    return value


PARITY_FIELDS = ("action", "entry_size", "price", "entry", "stop", "t1", "t2",
                 "key_levels", "setup_score", "trigger", "ma50", "ma200", "rs")


def direct_state(stock, bench):
    state = tactical.compute(stock, bench)
    return (tactical.apply_extension_execution_overlay(state) or state) if state else state


def synthetic_history(kind, end="2024-11-29", periods=300):
    cal = calendar()
    dates = cal[cal <= pd.Timestamp(end)][-periods:]
    x = np.arange(len(dates), dtype=float)
    if kind == "rising":
        close = 100 * np.exp(0.0025 * x) + 0.8 * np.sin(x / 3)
    elif kind == "falling":
        close = 200 * np.exp(-0.003 * x) + 0.5 * np.sin(x / 3)
    elif kind == "flat":
        close = 100 + 0.15 * np.sin(x)
    elif kind == "spike":
        close = 100 * np.exp(0.002 * x)
        close[-5:] *= np.array([1.03, 1.07, 1.12, 1.18, 1.25])
    else:
        raise ValueError(kind)
    return pd.DataFrame({"Open": close, "High": close * 1.015, "Low": close * 0.985,
                         "Close": close, "Volume": np.full(len(dates), 1_000_000.0)}, index=dates)


def provider_from_synthetic(frame):
    p = frame.copy()
    p["Adj Close"] = p.Close
    p["Dividends"] = 0.0
    p["Stock Splits"] = 0.0
    return p


def qa(download, out):
    frozen = json.loads((out / "frozen-manifest.json").read_text())
    verify_frozen(frozen, download)
    cal = calendar()
    bench = load_series(download, "SPY", cal)
    checks = []

    def check(name, passed, **details):
        checks.append({"check": name, "passed": bool(passed), **details})

    def parity(name, ticker, stock, benchmark, day):
        close = analyze_contract._bounds("XNYS", daystr(day))[1]
        replay = adapter.replay_completed_close(ticker, stock, benchmark, as_of=close.isoformat())
        direct = direct_state(stock.loc[:day], benchmark.loc[:day])
        state = replay["state"]
        differences = [k for k in PARITY_FIELDS if normalized(state.get(k)) != normalized(direct.get(k))]
        receipt = replay["receipt"]
        expected_state = {**direct, "price": float(stock.loc[:day, "Close"].iloc[-1]),
                          "trigger_summary": (direct.get("trigger") or {}).get("summary")}
        expected_state["trigger_summary"] = adapter.trigger_summary(expected_state)
        expected_receipt = decision_contract.build_decision_receipt(
            ticker, expected_state, engine_version="rules-2026.08-d", captured_at=receipt["captured_at"])
        for k in ("action", "price", "entry_size", "trigger", "invalidation", "invariant_issues"):
            if normalized(receipt.get(k)) != normalized(expected_receipt.get(k)):
                differences.append("receipt." + k)
        if receipt.get("action") != decision_contract.normalize_action(state.get("action")):
            differences.append("receipt.action_mapping")
        meta = receipt["analyze_contract"]
        public = analyze_contract.public_view(receipt, now=close)
        if (receipt.get("source") != "historical_reconstruction"
                or meta["evidence"] != "historical_reconstruction"
                or meta["trust"]["status"] == "trusted"
                or public["trust"]["verified_executable"] is True):
            differences.append("historical_provenance")
        check(name, not differences, ticker=ticker, date=daystr(day),
              action=state.get("action"), entry_size=state.get("entry_size"), differences=differences)
        return replay

    windows = []
    checkpoints = ("2020-12-31", "2022-11-25", "2024-02-29", "2025-12-31")
    for ticker in ("AAPL", "MSFT", "NVDA", "ABNB", "GEV"):
        if frozen["symbols"].get(ticker, {}).get("status") != "valid":
            continue
        series = load_series(download, ticker, cal)
        for stamp in checkpoints:
            day = pd.Timestamp(stamp)
            if day not in series.nominal.index:
                continue
            stock, b = series.window(day), bench.window(day)
            if len(stock) < 50:
                continue
            original = parity("real_parity", ticker, stock, b, day)
            close = analyze_contract._bounds("XNYS", stamp)[1]
            # Include future observations and poison them.
            future_end = cal[min(int(cal.get_loc(day)) + 5, len(cal) - 1)]
            extended = []
            for s in (series, bench):
                future = s.adjusted.loc[(s.adjusted.index > day) & (s.adjusted.index <= future_end), :].copy()
                future = future.reindex(columns=s.window(day).columns)
                for col in ("Open", "High", "Low", "Close"):
                    future[col] *= 1000
                extended.append(pd.concat([s.window(day), future]))
            poisoned = adapter.replay_completed_close(ticker, *extended, as_of=close.isoformat())
            check("future_perturbation", all(normalized(original["state"].get(k)) == normalized(poisoned["state"].get(k))
                                             for k in PARITY_FIELDS), ticker=ticker, date=stamp)
            full = adapter.compute_state(series.window(day, full=True), bench.window(day, full=True))
            windows.append({"ticker": ticker, "date": stamp, "two_year_bars": len(stock),
                            "available_prefix_bars": int((series.provider.index <= day).sum()),
                            "two_year_action": original["state"]["action"], "available_prefix_action": full["action"],
                            "same_action": original["state"]["action"] == full["action"]})

    day = pd.Timestamp("2024-11-29")  # early close
    synthetic_actions = Counter()
    for kind in ("rising", "falling", "flat", "spike"):
        stock = synthetic_history(kind)
        b = synthetic_history("flat")
        replay = parity("synthetic_" + kind, "DEMO", stock, b, day)
        synthetic_actions[replay["state"]["action"]] += 1
    base = adapter.compute_state(synthetic_history("rising"), synthetic_history("flat"))
    for name, changes in (
        ("enter", {"action": "enter_now", "extension_warning": None}),
        ("watch", {"action": "watch", "extension_warning": None}),
        ("hold_off", {"action": "hold_off", "extension_warning": None}),
        ("avoid", {"action": "avoid", "extension_warning": None}),
        ("extension_starter", {"action": "enter_now", "extension_warning": {"severity": "med"}}),
        ("extension_watch", {"action": "enter_now", "extension_warning": {"severity": "high"}, "reward_risk": 0.5}),
        ("extension_accumulate", {"action": "enter_now", "extension_warning": {"severity": "high"},
                                  "reward_risk": 2.0, "vol_ratio": 1.5, "rs_delta": 0.1, "tech_delta": 1.0}),
    ):
        # Exercise the shared adapter with a fixed computed state to cover overlay branches.
        original_compute = tactical.compute
        fixture = copy.deepcopy(base)
        fixture.update(changes)
        if fixture.get("extension_warning") is None:
            fixture.pop("extension_warning", None)
            fixture["rsi14"] = 50
        try:
            tactical.compute = lambda *args, **kwargs: copy.deepcopy(fixture)
            actual = adapter.compute_state(None, None)
        finally:
            tactical.compute = original_compute
        expected = tactical.apply_extension_execution_overlay(copy.deepcopy(fixture)) or fixture
        expected_action = {"extension_watch": "watch", "extension_accumulate": "accumulate",
                           "enter": "enter_now", "extension_starter": "enter_now"}.get(name, name)
        check("synthetic_overlay_" + name,
              normalized({k: actual.get(k) for k in PARITY_FIELDS}) == normalized({k: expected.get(k) for k in PARITY_FIELDS})
              and actual["action"] == expected_action,
              action=actual["action"], entry_size=actual.get("entry_size"))

    stock = synthetic_history("rising", end="2024-12-03")
    b = synthetic_history("flat", end="2024-12-03")
    opened, closed = analyze_contract._bounds("XNYS", daystr(day))
    before = adapter.replay_completed_close("DEMO", stock, b, as_of=(closed - pd.Timedelta(seconds=1)).isoformat())
    at = adapter.replay_completed_close("DEMO", stock, b, as_of=closed.isoformat())
    check("early_close_boundary",
          before["receipt"]["analyze_contract"]["provenance"]["ticker"]["session"] == "2024-11-27"
          and at["receipt"]["analyze_contract"]["provenance"]["ticker"]["session"] == "2024-11-29",
          early_close=closed.isoformat())

    p = provider_from_synthetic(stock)
    s = Series("DEMO", p, cal)
    w = s.window(day)
    check("window_boundary", w.index.max() == day and w.index.min() >= day - pd.DateOffset(years=2))
    long = synthetic_history("rising", periods=700)
    ls = Series("DEMO", provider_from_synthetic(long), cal)
    lw = ls.window(day)
    lower = day - pd.DateOffset(years=2)
    check("two_year_window_boundary", lw.index.min() == cal[cal >= lower][0]
          and (day - pd.DateOffset(years=2) not in cal or lower in lw.index))

    for name, bad in (("duplicate", pd.concat([p, p.iloc[[-1]]])), ("unordered", p.iloc[::-1])):
        path = Path(out) / f".qa-{name}.csv"
        try:
            bad.rename_axis("Date").to_csv(path)
            try:
                read_provider(path)
                rejected = False
            except ValueError:
                rejected = True
        finally:
            path.unlink(missing_ok=True)
        check("reject_" + name + "_input", rejected)

    r = next(r for r in origins(cal) if r["origin"] == "2024-10-01" and r["horizon"] == 63)
    missing = p.drop(index=pd.Timestamp("2024-10-10"))
    ms = Series("DEMO", missing, cal)
    check("missing_holding_bar_blocks_pair", window_problem(ms, s, r) == "missing_holding_session")
    missing_decision = p.drop(index=pd.Timestamp("2024-09-30"))
    check("missing_decision_bar_blocks_pair",
          window_problem(Series("DEMO", missing_decision, cal), s, r) == "missing_origin_decision_bar")

    # Deterministic accounting fixture: split, dividend on purchase day, later dividend.
    dates = cal[(cal >= "2024-01-02")][:5]
    fixture = pd.DataFrame({
        "Open": [50., 50., 50., 50., 50.],
        "High": [55., 55., 55., 55., 55.],
        "Low": [45., 45., 45., 45., 45.],
        "Close": [50., 50., 50., 50., 50.],
        "Adj Close": [50., 50., 50., 50., 50.],
        "Volume": [1000.] * 5,
        "Dividends": [1., 0., 2., 0., 0.],
        "Stock Splits": [0., 2., 0., 0., 0.],
    }, index=dates)
    fs = Series("DEMO", fixture, cal)
    o = int(cal.get_loc(dates[0]))
    a = account(fs, o, o + 4, o, trace=True)
    check("synthetic_split_dividend_accounting",
          math.isclose(a["shares"], 200.) and math.isclose(a["cash"], 400.)
          and math.isclose(a["terminal"], 10400.), terminal=a["terminal"])
    cash = account(fs, o, o + 4, None)
    check("never_buy_cash", cash["terminal"] == CAPITAL and cash["shares"] == 0)

    result = {
        "passed": all(c["passed"] for c in checks),
        "checks": len(checks), "mismatches": sum(not c["passed"] for c in checks),
        "source_sha256": source_hashes(),
        "frozen_manifest_sha256": sha(out / "frozen-manifest.json"),
        "numeric_normalization": "Floating-point values rounded to 8 decimal places; categorical values exact.",
        "synthetic_natural_actions": dict(synthetic_actions),
        "details": checks,
        "window_sensitivity": {
            "description": "Two-year windows versus all available downloaded prefix (from December 2018). Descriptive; reports are not combined.",
            "checkpoints": len(windows),
            "action_differences": sum(not w["same_action"] for w in windows),
            "details": windows,
        },
    }
    write_json(out / "qa.json", result)
    if not result["passed"]:
        raise AssertionError("Fidelity gate failed: " + json.dumps([c for c in checks if not c["passed"]], default=str))
    return result


def verify_frozen(frozen, download):
    if frozen["source_sha256"] != source_hashes():
        changed = [k for k, v in source_hashes().items() if frozen["source_sha256"].get(k) != v]
        raise ValueError("Source changed after freeze: " + ", ".join(changed))
    if frozen["policy"] != POLICY:
        raise ValueError("Policy changed after freeze")
    for symbol, record in frozen["symbols"].items():
        if record.get("sha256"):
            if sha(Path(download) / "provider" / f"{symbol}.csv") != record["sha256"]:
                raise ValueError("Frozen input changed: " + symbol)


def classify(gap):
    if gap > POLICY["same_tolerance_pp"]:
        return "better"
    if gap < -POLICY["same_tolerance_pp"]:
        return "worse"
    return "same"


def summarize(all_rows, units, horizon, period, aggregation):
    scored = all_rows[all_rows.status == "scored"]
    gaps = pd.Series(units, dtype=float).dropna()
    n = len(gaps)
    labels = gaps.map(classify)
    result = {
        "horizon": horizon, "period": str(period), "aggregation": aggregation,
        "denominator": n,
        "stocks": int(scored.ticker.nunique()),
        "requested_windows": len(all_rows), "scored_windows": len(scored),
        "blocked_windows": len(all_rows) - len(scored),
        "coverage_pct": 100 * len(scored) / len(all_rows) if len(all_rows) else None,
    }
    for label in ("better", "same", "worse"):
        count = int((labels == label).sum())
        result[label] = count
        result[label + "_pct"] = 100 * count / n if n else None
    result["material_better_pct"] = 100 * float((gaps > 1).sum()) / n if n else None
    result["material_worse_pct"] = 100 * float((gaps < -1).sum()) / n if n else None
    result["mean_gap_pp"] = float(gaps.mean()) if n else None
    result["median_gap_pp"] = float(gaps.median()) if n else None
    for q in (5, 25, 75, 95):
        result[f"p{q}_gap_pp"] = float(gaps.quantile(q / 100)) if n else None
    if len(scored):
        never = scored.never_bought.astype(bool)
        bought = scored[~never]
        result.update({
            "mean_rules_return_pct": float(scored.rules_return_pct.mean()),
            "mean_control_return_pct": float(scored.control_return_pct.mean()),
            "never_bought_windows": int(never.sum()),
            "never_bought_pct": 100 * float(never.mean()),
            "immediate_rules_windows": int((scored.waiting_sessions == 0).sum()),
            "mean_waiting_sessions": float(scored.waiting_sessions.mean()),
            "median_waiting_sessions": float(scored.waiting_sessions.median()),
            "p90_waiting_sessions": float(scored.waiting_sessions.quantile(.9)),
            "mean_waiting_sessions_entered": float(bought.waiting_sessions.mean()) if len(bought) else None,
            "mean_waiting_cash_fraction": float(scored.waiting_cash_fraction.mean()),
            "mean_waiting_cash_usd": float(CAPITAL * scored.waiting_cash_fraction.mean()),
            "mean_control_return_during_wait_pct": float(scored.control_return_during_wait_pct.mean()),
            "mean_positive_return_missed_during_wait_pp": float(scored.control_return_during_wait_pct.clip(lower=0).mean()),
            "mean_negative_return_avoided_during_wait_pp": float(-scored.control_return_during_wait_pct.clip(upper=0).mean()),
            "mean_entry_price_difference_pct": float(bought.entry_price_difference_pct.mean()) if len(bought) else None,
            "median_entry_price_difference_pct": float(bought.entry_price_difference_pct.median()) if len(bought) else None,
            "cash_only_better_windows": int((never & (scored.gap_pp > .01)).sum()),
            "cash_only_same_windows": int((never & (scored.gap_pp.abs() <= .01)).sum()),
            "cash_only_worse_windows": int((never & (scored.gap_pp < -.01)).sum()),
            "entry_after_63_windows": int((scored.waiting_sessions >= 63).sum() - never.sum()) if horizon == 252 else 0,
            "fill_at_or_below_signal_stop_windows": int(scored.fill_at_or_below_signal_stop.fillna(False).astype(bool).sum()),
            "mean_rules_max_drawdown_pct": float(scored.rules_max_drawdown_pct.mean()),
            "mean_control_max_drawdown_pct": float(scored.control_max_drawdown_pct.mean()),
        })
        if horizon == 252:
            result["entry_after_63_windows"] = int(((scored.waiting_sessions >= 63) & ~never).sum())
    return result


def aggregate(rows):
    scored = rows[rows.status == "scored"].copy()
    for col in ("gap_pp", "rules_return_pct", "control_return_pct", "waiting_sessions"):
        scored[col] = pd.to_numeric(scored[col])
    scored["never_bought"] = scored.never_bought.astype(bool)
    stock_year = scored.groupby(["ticker", "horizon", "year"], as_index=False).agg(
        windows=("gap_pp", "size"), mean_gap_pp=("gap_pp", "mean"),
        median_gap_pp=("gap_pp", "median"), mean_rules_return_pct=("rules_return_pct", "mean"),
        mean_control_return_pct=("control_return_pct", "mean"),
        mean_waiting_sessions=("waiting_sessions", "mean"), never_bought_windows=("never_bought", "sum"))
    stock_year["classification"] = stock_year.mean_gap_pp.map(classify)
    stock = stock_year.groupby(["ticker", "horizon"], as_index=False).agg(
        years=("year", "size"), windows=("windows", "sum"), mean_gap_pp=("mean_gap_pp", "mean"),
        mean_rules_return_pct=("mean_rules_return_pct", "mean"),
        mean_control_return_pct=("mean_control_return_pct", "mean"),
        mean_waiting_sessions=("mean_waiting_sessions", "mean"),
        never_bought_windows=("never_bought_windows", "sum"))
    stock["classification"] = stock.mean_gap_pp.map(classify)
    summaries = []
    for h in HORIZONS:
        hr = rows[rows.horizon == h]
        summaries.append(summarize(hr, stock[stock.horizon == h].mean_gap_pp, h, "2021-2025", "stocks_equal_years"))
        for year in POLICY["years"]:
            yr = hr[hr.year == year]
            summaries.append(summarize(yr, stock_year[(stock_year.horizon == h) & (stock_year.year == year)].mean_gap_pp,
                                       h, year, "stocks_within_year"))
        hs = scored[scored.horizon == h]
        summaries.append(summarize(hr, hs.groupby("ticker").gap_pp.mean(), h, "2021-2025", "secondary_stocks_equal_windows"))
        summaries.append(summarize(hr, hs.gap_pp, h, "2021-2025", "secondary_overlapping_windows"))
    return stock_year, stock, pd.DataFrame(summaries)


def run(download, universe_path, out, cache, workers):
    frozen = json.loads((out / "frozen-manifest.json").read_text())
    verify_frozen(frozen, download)
    if sha(universe_path) != frozen["universe_sha256"]:
        raise ValueError("Universe changed after freeze")
    gate = json.loads((out / "qa.json").read_text())
    if (not gate["passed"] or gate["source_sha256"] != source_hashes()
            or gate["frozen_manifest_sha256"] != sha(out / "frozen-manifest.json")):
        raise ValueError("Passing fidelity gate for the frozen inputs and source is required")
    universe = json.loads(universe_path.read_text())["universe"]
    identity = sha(out / "frozen-manifest.json")
    tasks = [(s, frozen["symbols"][s], str(cache), identity) for s in universe]
    results = {}
    started = time.time()
    with ProcessPoolExecutor(max_workers=workers, initializer=init_worker, initargs=(str(download),)) as pool:
        futures = [pool.submit(run_stock, task) for task in tasks]
        for future in as_completed(futures):
            result = future.result()
            results[result["ticker"]] = result
            print(f"{len(results)}/{len(tasks)} {result['ticker']} signals={len(result['signals'])} elapsed={time.time()-started:.0f}s", flush=True)
    ordered = [results[s] for s in sorted(results)]
    rows = pd.DataFrame([r for result in ordered for r in result["rows"]])
    ledger = pd.DataFrame([r for result in ordered for r in result["ledger"]])
    signals = pd.DataFrame([r for result in ordered for r in result["signals"]])
    stock_year, stock, summary = aggregate(rows)
    write_csv(out / "windows.csv.gz", rows)
    write_csv(out / "action-ledger.csv.gz", ledger)
    write_csv(out / "signals.csv.gz", signals)
    write_csv(out / "stock-year.csv", stock_year)
    write_csv(out / "stocks.csv", stock)
    write_csv(out / "summary.csv", summary)
    write_json(out / "summary.json", {"policy": POLICY["name"], "summaries": summary.to_dict("records")})

    cal = calendar()
    benchmarks = []
    for symbol in ("SPY", "QQQ"):
        series = load_series(download, symbol, cal)
        for r in origins(cal):
            if r["mature"]:
                a = account(series, r["o"], r["end"], r["o"])
                benchmarks.append({"ticker": symbol, "origin": r["origin"], "year": r["year"],
                                   "horizon": r["horizon"], "endpoint": r["endpoint"],
                                   "return_pct": a["return_pct"], "max_drawdown_pct": a["max_drawdown_pct"]})
    write_csv(out / "benchmarks.csv", benchmarks)
    scored = rows[rows.status == "scored"]
    blocked = rows[rows.status != "scored"]
    exclusions = blocked.groupby(["ticker", "horizon", "reason"], dropna=False).size().reset_index(name="windows")
    write_csv(out / "exclusions.csv", exclusions)
    audit = {
        "completed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "elapsed_seconds": time.time() - started,
        "frozen_manifest_sha256": identity,
        "requested_stocks": len(universe),
        "scored_stocks": int(scored.ticker.nunique()),
        "windows": len(rows), "scored_windows": len(scored), "blocked_windows": len(blocked),
        "computed_signals": len(signals), "ledger_events": len(ledger),
        "max_accounting_error_usd": float(scored.accounting_error.max()),
        "blocked_reasons": {str(k): int(v) for k, v in blocked.reason.value_counts().items()},
    }
    write_json(out / "run-audit.json", audit)
    return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("freeze", "qa", "run"))
    parser.add_argument("--download", type=Path, required=True)
    parser.add_argument("--universe", type=Path, default=ROOT / "research/analyze-entry-validation-v1/universe.json")
    parser.add_argument("--output", type=Path, default=ROOT / "research_artifacts/analyze-entry-validation-v1")
    parser.add_argument("--cache", type=Path, default=Path("/tmp/analyze-study/cache"))
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.command == "freeze":
        result = freeze(args.download, args.universe, args.output)
        print(json.dumps({k: result[k] for k in ("requested_stocks", "valid_stocks", "calendar")}, indent=2))
    elif args.command == "qa":
        result = qa(args.download, args.output)
        print(json.dumps({k: result[k] for k in ("passed", "checks", "mismatches", "synthetic_natural_actions")}))
    else:
        print(json.dumps(run(args.download, args.universe, args.output, args.cache, args.workers), indent=2))


if __name__ == "__main__":
    main()
