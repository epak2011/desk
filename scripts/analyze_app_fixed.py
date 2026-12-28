"""Current-adapter APP_FIXED reconstruction. Research only."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import pickle
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import analyze_decision_adapter as adapter
import analyze_entry_validation as study
import decision_contract
import portfolio_context
import position_management

POLICY_PATH = ROOT / "research/analyze-app-fixed-v1/policy.json"
POLICY = json.loads(POLICY_PATH.read_text())
ACCOUNT = float(POLICY["account_usd"])
BUDGET = float(POLICY["allowed_stock_budget_usd"])
BUY = set(POLICY["buy_actions"])
SOURCES = study.SOURCES + (
    "scripts/analyze_app_fixed.py",
    "portfolio_context.py",
    "position_management.py",
    "research/analyze-app-fixed-v1/policy.json",
    "research_handoff/app_fixed_reference/research-code/execution.py",
    "research_handoff/app_fixed_reference/execution-interpretation-v1.md",
)
STATE_FIELDS = (
    "action", "entry_size", "price", "stop", "entry", "t1", "t2", "ma20", "ma50", "ma200",
    "rsi14", "setup_score", "rs", "reward_risk", "vol_ratio", "trigger", "trigger_fired",
    "market_regime", "state", "atr_pct",
)


def source_hashes():
    return {name: study.sha(ROOT / name) for name in SOURCES}


def receipt_for(ticker, state, day):
    payload = {**state, "trigger_summary": adapter.trigger_summary(state)}
    return decision_contract.build_decision_receipt(
        ticker, payload, engine_version="rules-2026.08-d", captured_at=f"{day}T23:00:00+00:00"
    )


def new_book():
    return {
        "cash": ACCOUNT, "shares": 0.0, "average_entry": None, "stop": None, "target": None,
        "trimmed": False, "pending": None, "fills": [], "cancels": [], "raises": [], "advice": [],
    }


def holding(book):
    return {
        "shares": book["shares"], "entry_price": book["average_entry"],
        "average_cost": book["average_entry"], "stop_price": book["stop"],
        "target1_price": book["target"], "source": "holding",
    }


def clone(book):
    out = dict(book)
    for key in ("fills", "cancels", "raises", "advice"):
        out[key] = list(book[key])
    return out


def plan(book, ticker, state, receipt, day):
    p = clone(book)
    p["pending"] = None
    advice = "Flat"
    if p["shares"] > 0:
        owned = {**state, "price": receipt["price"], "action": receipt["action"]}
        read = position_management.position_management_read(holding(p), owned)
        advice = read["action"] if read else "Unavailable"
        if advice == "Exit":
            p["pending"] = {"kind": "exit", "decision_close": day, "advice": advice}
            p["advice"].append({"session": day, "holding_action": advice, "pending": "exit"})
            return p
        if advice in {"Take profit", "Trim"}:
            if not p["trimmed"]:
                p["pending"] = {
                    "kind": "trim", "fraction": 1 / 3,
                    "new_stop": max(p["stop"] or 0.0, p["average_entry"]),
                    "decision_close": day, "advice": advice,
                }
            p["advice"].append({"session": day, "holding_action": advice, "pending": (p["pending"] or {}).get("kind")})
            return p
        if advice == "Raise stop":
            level = max(p["stop"] or 0.0, p["average_entry"])
            if p["stop"] is None or level > p["stop"] + 1e-10:
                p["pending"] = {"kind": "raise_stop", "new_stop": level, "decision_close": day, "advice": advice}
            p["advice"].append({"session": day, "holding_action": advice, "pending": (p["pending"] or {}).get("kind")})
            return p
        if advice != "Hold":
            p["advice"].append({"session": day, "holding_action": advice, "pending": None})
            return p
    if receipt["action"] not in BUY:
        p["advice"].append({"session": day, "holding_action": advice, "pending": None})
        return p
    stop = receipt["invalidation"]["price"]
    price = receipt["price"]
    if stop is None or price is None or not 0 < stop < price:
        p["cancels"].append({"decision_close": day, "kind": "invalid_close_invalidation", "stop": stop, "price": price})
        p["advice"].append({"session": day, "holding_action": advice, "pending": None})
        return p
    recommendation = portfolio_context.portfolio_recommendation(
        ticker,
        {"action": receipt["action"], "entry_size": receipt.get("entry_size"), "entry": price, "price": price, "stop": stop},
        {ticker: holding(p)} if p["shares"] else {},
        {ticker: price},
        {ticker: "Unknown"},
        account_size=ACCOUNT, risk_per_trade=POLICY["risk_per_trade"], max_position_pct=POLICY["max_position_pct"],
        sector_limit_pct=POLICY["sector_limit_pct"],
    )
    dollars = recommendation["incremental_weight_pct"] / 100 * ACCOUNT
    if dollars > 1e-8:
        p["pending"] = {
            "kind": "buy", "dollars": dollars, "stop": stop, "target": state.get("t1"),
            "decision_close": day, "advice": advice, "entry_action": receipt["action"],
            "entry_size": receipt.get("entry_size"),
        }
    p["advice"].append({"session": day, "holding_action": advice, "pending": (p["pending"] or {}).get("kind")})
    return p


def advance(book, bar, day):
    p = clone(book)
    open_, close, split, dividend = bar
    p["shares"] *= split
    for key in ("average_entry", "stop", "target"):
        if p[key] is not None:
            p[key] /= split
    p["cash"] = p["cash"] + p["shares"] * dividend
    order = p["pending"]
    p["pending"] = None
    if order:
        if not order["decision_close"] < day:
            raise ValueError("Order is not from an earlier session")
        kind = order["kind"]
        if kind in {"exit", "trim"} and p["shares"] > 0:
            quantity = p["shares"] if kind == "exit" else p["shares"] * order["fraction"]
            notional = quantity * open_
            p["cash"] += notional
            p["shares"] -= quantity
            p["fills"].append({
                "decision_close": order["decision_close"], "execution_open": day, "side": "sell",
                "kind": kind, "advice": order["advice"], "price": open_, "shares": quantity, "notional": notional,
            })
            if kind == "exit":
                p.update(shares=0.0, average_entry=None, stop=None, target=None, trimmed=False)
            else:
                p["trimmed"] = True
        if kind == "buy":
            planned = order["stop"] / split
            if not 0 < planned < open_:
                p["cancels"].append({
                    "decision_close": order["decision_close"], "execution_open": day,
                    "kind": "invalid_open_invalidation", "planned_stop": planned, "open": open_,
                })
            else:
                amount = min(order["dollars"], p["cash"], max(0.0, BUDGET - p["shares"] * open_))
                if amount > 1e-8:
                    previous = p["shares"]
                    quantity = amount / open_
                    p["cash"] -= amount
                    p["shares"] += quantity
                    p["average_entry"] = ((p["average_entry"] or 0.0) * previous + open_ * quantity) / p["shares"]
                    if previous == 0:
                        p["stop"] = planned
                        p["target"] = None if order.get("target") is None else order["target"] / split
                        p["trimmed"] = False
                    p["fills"].append({
                        "decision_close": order["decision_close"], "execution_open": day, "side": "buy",
                        "kind": "add" if previous else "entry", "advice": order["advice"],
                        "entry_action": order["entry_action"], "entry_size": order["entry_size"],
                        "price": open_, "shares": quantity, "notional": amount,
                    })
        if kind in {"trim", "raise_stop"} and p["shares"] > 0:
            level = order["new_stop"] / split
            if p["stop"] is None or level > p["stop"] + 1e-10:
                p["raises"].append({
                    "decision_close": order["decision_close"], "effective_open": day,
                    "previous_stop": p["stop"], "new_stop": level, "reason": kind,
                })
                p["stop"] = level
    if p["cash"] < -1e-7 or p["shares"] < -1e-9:
        raise ValueError("Negative cash or shares")
    p["equity"] = p["cash"] + p["shares"] * close
    return p


def independent_wallet(fills, bars, dates):
    """Replay fills without using advance(). bars map date -> (open, close, split, dividend)."""
    by_day = {}
    for fill in fills:
        by_day.setdefault(fill["execution_open"], []).append(fill)
    cash, shares = ACCOUNT, 0.0
    marks = []
    for day in dates:
        open_, close, split, dividend = bars[day]
        shares *= split
        cash += shares * dividend
        for fill in by_day.get(day, []):
            if not fill["decision_close"] < day or fill["price"] != open_:
                raise AssertionError("Fill timing or price mismatch")
            if abs(fill["shares"] * fill["price"] - fill["notional"]) > 1e-6:
                raise AssertionError("Fill notional mismatch")
            if fill["side"] == "buy":
                if shares * open_ + fill["notional"] > BUDGET + 1e-6:
                    raise AssertionError("Position cap exceeded")
                shares += fill["shares"]
                cash -= fill["notional"]
            else:
                if fill["kind"] == "trim" and abs(fill["shares"] - shares / 3) > 1e-7:
                    raise AssertionError("Trim is not one third")
                shares -= fill["shares"]
                cash += fill["notional"]
                if abs(shares) < 1e-8:
                    shares = 0.0
        if cash < -1e-6:
            raise AssertionError("Negative cash")
        marks.append(cash + shares * close)
    return marks


def holding_control(bars, dates):
    shares = cash = None
    marks = []
    for i, day in enumerate(dates):
        open_, close, split, dividend = bars[day]
        if i == 0:
            shares, cash = BUDGET / open_, ACCOUNT - BUDGET
        else:
            shares *= split
            cash += shares * dividend
        marks.append(cash + shares * close)
    return marks


def drawdown(equity):
    path = np.r_[ACCOUNT, np.asarray(equity, dtype=float)]
    return float((path / np.maximum.accumulate(path) - 1).min() * 100)


def compact(state):
    if not state:
        return None
    out = {}
    for key in STATE_FIELDS:
        value = state.get(key)
        if isinstance(value, (float, np.floating)):
            value = float(value) if math.isfinite(float(value)) else None
        out[key] = value
    return out


G = {}


def init_worker(download):
    cal = study.calendar()
    G.update(download=str(download), cal=cal, bench=study.load_series(download, "SPY", cal))


def needed_sessions(cal):
    days = set()
    for year in POLICY["years"]:
        start = int(cal.searchsorted(pd.Timestamp(f"{year}-01-01")))
        window = cal[start:start + POLICY["horizon_sessions"]]
        if len(window) != POLICY["horizon_sessions"] or window[-1] > pd.Timestamp("2025-12-31"):
            continue
        days.add(cal[start - 1])
        days.update(window)
    return sorted(days)


def annual_windows(cal):
    windows = []
    for year in range(2021, 2026):
        start = int(cal.searchsorted(pd.Timestamp(f"{year}-01-01")))
        window = cal[start:start + POLICY["horizon_sessions"]]
        mature = len(window) == POLICY["horizon_sessions"] and window[-1] <= pd.Timestamp("2025-12-31")
        windows.append({
            "year": year, "seed": study.daystr(cal[start - 1]),
            "start": study.daystr(window[0]) if len(window) else None,
            "end": study.daystr(window[-1]) if len(window) else None,
            "mature": bool(mature and year in POLICY["years"]),
            "dates": [study.daystr(d) for d in window] if mature else [],
        })
    return windows


def bars_for(series, dates):
    out = {}
    for day in dates:
        stamp = pd.Timestamp(day)
        if stamp not in series.nominal.index:
            return None
        row = series.nominal.loc[stamp]
        out[day] = (float(row.Open), float(row.Close), float(row["Stock Splits"]) or 1.0, float(row.Dividends))
    return out


def run_account(ticker, states, series, window):
    seed = window["seed"]
    dates = window["dates"]
    if seed not in states or states[seed] is None:
        return None, "missing_seed_state"
    bars = bars_for(series, [seed] + dates)
    if bars is None or any(day not in states or states[day] is None for day in dates):
        return None, "missing_session_or_state"
    book = new_book()
    seed_state = states[seed]
    book = plan(book, ticker, seed_state, receipt_for(ticker, seed_state, seed), seed)
    equity = []
    for day in dates:
        book = advance(book, bars[day], day)
        equity.append(book["equity"])
        state = states[day]
        book = plan(book, ticker, state, receipt_for(ticker, state, day), day)
    control = holding_control(bars, dates)
    marks = independent_wallet(book["fills"], bars, dates)
    if not np.allclose(marks, equity, rtol=1e-9, atol=1e-6):
        raise AssertionError(f"Independent wallet mismatch: {ticker} {window['year']}")
    # Control check from provider units, independent of the nominal loop.
    strategy_terminal = float(equity[-1])
    control_terminal = float(control[-1])
    return {
        "equity": equity, "control": control, "book": book,
        "strategy_terminal": strategy_terminal, "control_terminal": control_terminal,
        "wallet_error": float(np.max(np.abs(np.asarray(marks) - np.asarray(equity)))),
    }, None


def run_stock(task):
    symbol, frozen_symbol, cache_dir, identity = task
    cache_path = Path(cache_dir) / f"{symbol}.pickle"
    if cache_path.exists():
        with cache_path.open("rb") as handle:
            saved = pickle.load(handle)
        if saved.get("identity") == identity:
            return saved
    cal, bench = G["cal"], G["bench"]
    result = {"identity": identity, "ticker": symbol, "rows": [], "trades": [], "cancels": [], "raises": [], "signals": 0}
    if frozen_symbol["status"] != "valid":
        result["reason"] = frozen_symbol.get("reason", "source unavailable")
        return _store(cache_path, result)
    path = Path(G["download"]) / "provider" / f"{symbol}.csv"
    if study.sha(path) != frozen_symbol["sha256"]:
        raise ValueError("Frozen input changed: " + symbol)
    series = study.load_series(G["download"], symbol, cal)
    states = {}
    for day in needed_sessions(cal):
        stamp = pd.Timestamp(day)
        if stamp not in series.nominal.index or stamp not in bench.nominal.index:
            states[study.daystr(day)] = None
            continue
        stock = series.window(stamp)
        benchmark = bench.window(stamp)
        if len(stock) < 50 or len(benchmark) < 50:
            states[study.daystr(day)] = None
            continue
        states[study.daystr(day)] = compact(adapter.compute_state(stock, benchmark))
    result["signals"] = sum(value is not None for value in states.values())
    for window in annual_windows(cal):
        base = {"ticker": symbol, "year": window["year"], "status": "blocked", "reason": ""}
        if not window["mature"]:
            base["reason"] = "annual_window_not_mature_in_frozen_vintage"
            result["rows"].append(base)
            continue
        account, reason = run_account(symbol, states, series, window)
        if reason:
            base["reason"] = reason
            result["rows"].append(base)
            continue
        book = account["book"]
        gap_account = (account["strategy_terminal"] - account["control_terminal"]) / ACCOUNT * 100
        gap_budget = (account["strategy_terminal"] - account["control_terminal"]) / BUDGET * 100
        base.update({
            "status": "scored", "seed": window["seed"], "start": window["start"], "end": window["end"],
            "strategy_terminal": account["strategy_terminal"], "control_terminal": account["control_terminal"],
            "strategy_return_account_pct": (account["strategy_terminal"] / ACCOUNT - 1) * 100,
            "control_return_account_pct": (account["control_terminal"] / ACCOUNT - 1) * 100,
            "gap_account_pp": gap_account, "gap_stock_budget_pp": gap_budget,
            "strategy_drawdown_pct": drawdown(account["equity"]),
            "control_drawdown_pct": drawdown(account["control"]),
            "fills": len(book["fills"]),
            "trims": sum(fill["kind"] == "trim" for fill in book["fills"]),
            "exits": sum(fill["kind"] == "exit" for fill in book["fills"]),
            "entries": sum(fill["kind"] == "entry" for fill in book["fills"]),
            "adds": sum(fill["kind"] == "add" for fill in book["fills"]),
            "stop_raises": len(book["raises"]), "canceled_buys": len(book["cancels"]),
            "ending_shares": book["shares"], "ending_cash": book["cash"],
            "wallet_error": account["wallet_error"],
        })
        result["rows"].append(base)
        for fill in book["fills"]:
            result["trades"].append({"ticker": symbol, "year": window["year"], **fill})
        for cancel in book["cancels"]:
            result["cancels"].append({"ticker": symbol, "year": window["year"], **cancel})
        for raise_ in book["raises"]:
            result["raises"].append({"ticker": symbol, "year": window["year"], **raise_})
    return _store(cache_path, result)


def _store(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    with temp.open("wb") as handle:
        pickle.dump(result, handle)
    temp.replace(path)
    return result


def classify(gap):
    if gap > POLICY["same_tolerance_pp"]:
        return "better"
    if gap < -POLICY["same_tolerance_pp"]:
        return "worse"
    return "same"


def summarize(rows):
    scored = rows[rows.status == "scored"].copy()
    years = sorted(scored.year.unique())
    common = set.intersection(*[set(scored.loc[scored.year == year, "ticker"]) for year in years]) if years else set()
    stock = (scored[scored.ticker.isin(common)]
             .groupby("ticker", as_index=False)
             .agg(years=("year", "size"), mean_gap_account_pp=("gap_account_pp", "mean"),
                  mean_gap_stock_budget_pp=("gap_stock_budget_pp", "mean"),
                  mean_strategy_return_account_pct=("strategy_return_account_pct", "mean"),
                  mean_control_return_account_pct=("control_return_account_pct", "mean")))
    stock["classification"] = stock.mean_gap_account_pp.map(classify)
    summaries = []

    def pack(frame, label, year):
        gaps = frame.mean_gap_account_pp if "mean_gap_account_pp" in frame else frame.gap_account_pp
        budget = frame.mean_gap_stock_budget_pp if "mean_gap_stock_budget_pp" in frame else frame.gap_stock_budget_pp
        labels = gaps.map(classify)
        n = len(frame)
        row = {"cohort": label, "year": year, "stocks": n}
        for name in ("better", "same", "worse"):
            row[name] = int((labels == name).sum())
            row[name + "_pct"] = 100 * row[name] / n if n else None
        row["mean_gap_account_pp"] = float(gaps.mean()) if n else None
        row["median_gap_account_pp"] = float(gaps.median()) if n else None
        row["mean_gap_stock_budget_pp"] = float(budget.mean()) if n else None
        row["median_gap_stock_budget_pp"] = float(budget.median()) if n else None
        return row

    summaries.append(pack(stock, "common_2021_2024", "2021-2024"))
    annual = scored.copy()
    annual["classification"] = annual.gap_account_pp.map(classify)
    for year in years:
        summaries.append(pack(annual[annual.year == year], "annual_available", str(year)))
        summaries.append(pack(annual[(annual.year == year) & annual.ticker.isin(common)].assign(
            mean_gap_account_pp=lambda d: d.gap_account_pp,
            mean_gap_stock_budget_pp=lambda d: d.gap_stock_budget_pp,
        ), "annual_common", str(year)))
    return stock, annual, pd.DataFrame(summaries)


def freeze(out):
    out.mkdir(parents=True, exist_ok=True)
    entry = json.loads((ROOT / "research_artifacts/analyze-entry-validation-v1/frozen-manifest.json").read_text())
    cal = study.calendar()
    frozen = {
        "policy": POLICY,
        "policy_sha256": study.sha(POLICY_PATH),
        "entry_frozen_manifest_sha256": study.sha(ROOT / "research_artifacts/analyze-entry-validation-v1/frozen-manifest.json"),
        "download_vintage": entry["download"]["downloaded_at"],
        "source_sha256": source_hashes(),
        "annual_windows": [{k: w[k] for k in ("year", "seed", "start", "end", "mature")} for w in annual_windows(cal)],
        "needed_sessions": len(needed_sessions(cal)),
    }
    study.write_json(out / "frozen-manifest.json", frozen)
    return frozen


def run(download, out, cache, workers):
    frozen = json.loads((out / "frozen-manifest.json").read_text())
    if frozen["source_sha256"] != source_hashes() or frozen["policy"] != POLICY:
        raise ValueError("Source or policy changed after freeze")
    entry = json.loads((ROOT / "research_artifacts/analyze-entry-validation-v1/frozen-manifest.json").read_text())
    if study.sha(ROOT / "research_artifacts/analyze-entry-validation-v1/frozen-manifest.json") != frozen["entry_frozen_manifest_sha256"]:
        raise ValueError("Entry-study freeze changed")
    for symbol, record in entry["symbols"].items():
        if record.get("sha256") and study.sha(Path(download) / "provider" / f"{symbol}.csv") != record["sha256"]:
            raise ValueError("Frozen input changed: " + symbol)
    universe = json.loads((ROOT / "research/analyze-entry-validation-v1/universe.json").read_text())["universe"]
    identity = study.sha(out / "frozen-manifest.json")
    tasks = [(symbol, entry["symbols"][symbol], str(cache), identity) for symbol in universe]
    results = {}
    started = time.time()
    with ProcessPoolExecutor(max_workers=workers, initializer=init_worker, initargs=(str(download),)) as pool:
        futures = [pool.submit(run_stock, task) for task in tasks]
        for future in as_completed(futures):
            item = future.result()
            results[item["ticker"]] = item
            print(f"{len(results)}/{len(tasks)} {item['ticker']} signals={item['signals']} elapsed={time.time()-started:.0f}s", flush=True)
    ordered = [results[symbol] for symbol in sorted(results)]
    rows = pd.DataFrame([row for item in ordered for row in item["rows"]])
    trades = pd.DataFrame([row for item in ordered for row in item["trades"]])
    cancels = pd.DataFrame([row for item in ordered for row in item["cancels"]])
    raises = pd.DataFrame([row for item in ordered for row in item["raises"]])
    stock, annual, summary = summarize(rows)
    study.write_csv(out / "annual.csv", annual)
    study.write_csv(out / "stocks.csv", stock)
    study.write_csv(out / "summary.csv", summary)
    study.write_json(out / "summary.json", {"policy": POLICY["name"], "summaries": summary.to_dict("records")})
    study.write_csv(out / "trades.csv.gz", trades)
    study.write_csv(out / "cancels.csv", cancels)
    study.write_csv(out / "raises.csv.gz", raises)
    blocked = rows[rows.status != "scored"]
    study.write_csv(out / "exclusions.csv", blocked.groupby(["ticker", "year", "reason"]).size().reset_index(name="windows"))
    scored = rows[rows.status == "scored"]
    audit = {
        "elapsed_seconds": time.time() - started,
        "scored_stock_years": int(len(scored)),
        "blocked_stock_years": int(len(blocked)),
        "common_stocks": int(stock.ticker.nunique()),
        "signals": int(sum(item["signals"] for item in ordered)),
        "trades": int(len(trades)),
        "max_wallet_error_usd": float(scored.wallet_error.max()) if len(scored) else None,
        "blocked_reasons": {str(k): int(v) for k, v in blocked.reason.value_counts().items()},
    }
    study.write_json(out / "run-audit.json", audit)
    return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("freeze", "run"))
    parser.add_argument("--download", type=Path, default=Path("/tmp/analyze-study/download"))
    parser.add_argument("--output", type=Path, default=ROOT / "research_artifacts/analyze-app-fixed-v1")
    parser.add_argument("--cache", type=Path, default=Path("/tmp/analyze-study/app-fixed-cache"))
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.command == "freeze":
        frozen = freeze(args.output)
        print(json.dumps({"windows": frozen["annual_windows"], "needed_sessions": frozen["needed_sessions"]}, indent=2))
    else:
        print(json.dumps(run(args.download, args.output, args.cache, args.workers), indent=2))


if __name__ == "__main__":
    main()
