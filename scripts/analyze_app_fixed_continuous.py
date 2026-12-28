"""Continuous APP_FIXED replay and entry-matched decomposition. Research only."""
from __future__ import annotations

import argparse
import json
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

import analyze_app_fixed as app
import analyze_decision_adapter as adapter
import analyze_entry_validation as study

POLICY_PATH = ROOT / "research/analyze-app-fixed-continuous-v1/policy.json"
POLICY = json.loads(POLICY_PATH.read_text())
SEED = POLICY["period"]["seed"]
START = POLICY["period"]["start"]
END = POLICY["period"]["end"]
ANNUAL_DIR = ROOT / "research_artifacts/analyze-app-fixed-v1"
SOURCES = (
    "scripts/analyze_app_fixed_continuous.py",
    "scripts/analyze_app_fixed.py",
    "scripts/analyze_entry_validation.py",
    "analyze_decision_adapter.py",
    "analyze_contract.py",
    "tactical.py",
    "decision_contract.py",
    "portfolio_context.py",
    "position_management.py",
    "position_policy.py",
    "validation_backtest.py",
    "research/analyze-app-fixed-v1/policy.json",
    "research/analyze-app-fixed-continuous-v1/policy.json",
)


def sessions():
    cal = study.calendar()
    start = int(cal.get_loc(pd.Timestamp(START)))
    end = int(cal.get_loc(pd.Timestamp(END)))
    if study.daystr(cal[start - 1]) != SEED:
        raise ValueError("Seed session mismatch")
    return cal, [study.daystr(d) for d in cal[start:end + 1]]


def year_end_sessions(dates):
    ends = {}
    for day in dates:
        ends[day[:4]] = day
    return ends


def clone_matched(cash, shares):
    return {"cash": float(cash), "shares": float(shares)}


def mark_matched(matched, close):
    matched = dict(matched)
    matched["equity"] = matched["cash"] + matched["shares"] * close
    return matched


def advance_matched(matched, bar):
    """Apply a later session's split and dividend, then mark the close. No trades."""
    open_, close, split, dividend = bar
    matched = dict(matched)
    matched["shares"] *= split
    matched["cash"] += matched["shares"] * dividend
    return mark_matched(matched, close)


def decompose(app_terminal, matched_terminal, hold_terminal):
    wait = matched_terminal - hold_terminal
    management = app_terminal - matched_terminal
    total = app_terminal - hold_terminal
    if abs((wait + management) - total) > 1e-6:
        raise AssertionError("Decomposition does not reconcile")
    return {
        "gap_dollars": total,
        "initial_wait_and_size_dollars": wait,
        "subsequent_management_dollars": management,
        "gap_account_pp": total / app.ACCOUNT * 100,
        "initial_wait_and_size_account_pp": wait / app.ACCOUNT * 100,
        "subsequent_management_account_pp": management / app.ACCOUNT * 100,
        "gap_stock_budget_pp": total / app.BUDGET * 100,
        "initial_wait_and_size_stock_budget_pp": wait / app.BUDGET * 100,
        "subsequent_management_stock_budget_pp": management / app.BUDGET * 100,
    }


def matched_wallet(first_buy, cash, shares, bars, dates):
    """Rebuild the entry-matched path from the cloned first-buy cash and shares."""
    marks = []
    cloned = first_buy is None
    cash = app.ACCOUNT if first_buy is None else float(cash)
    shares = 0.0 if first_buy is None else float(shares)
    for day in dates:
        open_, close, split, dividend = bars[day]
        if first_buy is None:
            marks.append(app.ACCOUNT)
            continue
        if day < first_buy:
            marks.append(app.ACCOUNT)
            continue
        if day == first_buy:
            cloned = True
            marks.append(cash + shares * close)
            continue
        if not cloned:
            raise AssertionError("Matched path missed the first buy")
        shares *= split
        cash += shares * dividend
        marks.append(cash + shares * close)
    return marks


def held_share_value(shares, bars, dates, exit_day, end_day, sell_at_open):
    """Value shares sold at the exit open if they had instead been held.

    A later reentry sells the counterfactual shares at that open. Otherwise the
    shares are marked at the final close. Splits and dividends still apply.
    """
    cash = 0.0
    for day in dates:
        if day <= exit_day or day > end_day:
            continue
        open_, close, split, dividend = bars[day]
        shares *= split
        cash += shares * dividend
        if sell_at_open and day == end_day:
            return cash + shares * open_
    return cash + shares * bars[end_day][1]


def exit_intervals(fills, bars, dates):
    """Describe each full exit against holding the sold shares until reentry or the final close.

    The comparison is conditional on the dates this policy chose. It is not a causal exit effect.
    """
    entries = [fill for fill in fills if fill["kind"] == "entry"]
    rows = []
    for fill in fills:
        if fill["kind"] != "exit":
            continue
        exit_day = fill["execution_open"]
        later = next((entry for entry in entries if entry["execution_open"] > exit_day), None)
        end_day = later["execution_open"] if later else dates[-1]
        held = held_share_value(float(fill["shares"]), bars, dates, exit_day, end_day, later is not None)
        proceeds = float(fill["notional"])
        gap = proceeds - held
        if gap > 0.01:
            label = "helpful"
        elif gap < -0.01:
            label = "harmful"
        else:
            label = "same"
        rows.append({
            "exit_open": exit_day,
            "advice": fill.get("advice"),
            "exit_shares": fill["shares"],
            "exit_proceeds": proceeds,
            "interval_end": end_day,
            "reentered": later is not None,
            "hold_value": held,
            "exit_minus_hold_dollars": gap,
            "label": label,
        })
    return rows


def simulate(ticker, states, series, dates):
    if states.get(SEED) is None:
        return None, "missing_seed_state"
    bars = app.bars_for(series, [SEED] + dates)
    if bars is None or any(states.get(day) is None for day in dates):
        return None, "missing_session_or_state"
    book = app.new_book()
    seed_state = states[SEED]
    book = app.plan(book, ticker, seed_state, app.receipt_for(ticker, seed_state, SEED), SEED)
    matched = clone_matched(app.ACCOUNT, 0.0)
    cloned = False
    first_buy = None
    clone_cash = clone_shares = None
    equity, matched_equity = [], []
    marks_by_day = {}
    year_ends = year_end_sessions(dates)
    for day in dates:
        book = app.advance(book, bars[day], day)
        filled_entry = (
            not cloned
            and book["fills"]
            and book["fills"][-1]["kind"] == "entry"
            and book["fills"][-1]["execution_open"] == day
        )
        if filled_entry:
            matched = clone_matched(book["cash"], book["shares"])
            clone_cash, clone_shares = matched["cash"], matched["shares"]
            cloned = True
            first_buy = day
            matched = mark_matched(matched, bars[day][1])
        elif cloned:
            matched = advance_matched(matched, bars[day])
        else:
            matched = mark_matched(matched, bars[day][1])
        equity.append(book["equity"])
        matched_equity.append(matched["equity"])
        marks_by_day[day] = (book["equity"], matched["equity"])
        state = states[day]
        book = app.plan(book, ticker, state, app.receipt_for(ticker, state, day), day)
    hold = app.holding_control(bars, dates)
    wallet = app.independent_wallet(book["fills"], bars, dates)
    if not np.allclose(wallet, equity, rtol=1e-9, atol=1e-6):
        raise AssertionError("Independent wallet mismatch: " + ticker)
    rebuilt = matched_wallet(first_buy, clone_cash, clone_shares, bars, dates)
    if not np.allclose(rebuilt, matched_equity, rtol=1e-9, atol=1e-6):
        raise AssertionError("Entry-matched wallet mismatch: " + ticker)
    if not cloned and (book["shares"] != 0 or abs(book["cash"] - app.ACCOUNT) > 1e-6):
        raise AssertionError("Never-entry account is not cash: " + ticker)
    parts = decompose(float(equity[-1]), float(matched_equity[-1]), float(hold[-1]))
    year_marks = []
    prior_app = prior_hold = prior_matched = app.ACCOUNT
    hold_by_day = dict(zip(dates, hold))
    for year, day in year_ends.items():
        app_eq, matched_eq = marks_by_day[day]
        hold_eq = hold_by_day[day]
        year_marks.append({
            "year": year,
            "mark_session": day,
            "app_equity": app_eq,
            "matched_equity": matched_eq,
            "hold_equity": hold_eq,
            "app_mark_gain_pct": (app_eq / prior_app - 1) * 100,
            "matched_mark_gain_pct": (matched_eq / prior_matched - 1) * 100,
            "hold_mark_gain_pct": (hold_eq / prior_hold - 1) * 100,
        })
        prior_app, prior_matched, prior_hold = app_eq, matched_eq, hold_eq
    exits = exit_intervals(book["fills"], bars, dates)
    return {
        "book": book,
        "equity": equity,
        "matched_equity": matched_equity,
        "hold": hold,
        "first_buy": first_buy,
        "clone_cash": clone_cash,
        "clone_shares": clone_shares,
        "never_entry": not cloned,
        "wallet_error": float(np.max(np.abs(np.asarray(wallet) - np.asarray(equity)))),
        "matched_error": float(np.max(np.abs(np.asarray(rebuilt) - np.asarray(matched_equity)))),
        "year_marks": year_marks,
        "exits": exits,
        **parts,
    }, None


G = {}


def init_worker(download):
    cal, dates = sessions()
    G.update(download=str(download), cal=cal, dates=dates, bench=study.load_series(download, "SPY", cal))


def run_stock(task):
    symbol, frozen_symbol, cache_dir, identity = task
    path = Path(cache_dir) / f"{symbol}.pickle"
    if path.exists():
        with path.open("rb") as handle:
            saved = pickle.load(handle)
        if saved.get("identity") == identity:
            return saved
    result = {
        "identity": identity, "ticker": symbol, "row": None, "trades": [],
        "exits": [], "year_marks": [], "signals": 0,
    }
    if frozen_symbol["status"] != "valid":
        result["row"] = {
            "ticker": symbol, "status": "blocked",
            "reason": frozen_symbol.get("reason", "source unavailable"), "common_cohort": False,
        }
        return store(path, result)
    source = Path(G["download"]) / "provider" / f"{symbol}.csv"
    if study.sha(source) != frozen_symbol["sha256"]:
        raise ValueError("Frozen input changed: " + symbol)
    series = study.load_series(G["download"], symbol, G["cal"])
    states = {}
    for day in [SEED] + G["dates"]:
        stamp = pd.Timestamp(day)
        if stamp not in series.nominal.index or stamp not in G["bench"].nominal.index:
            states[day] = None
            continue
        stock = series.window(stamp)
        bench = G["bench"].window(stamp)
        if len(stock) < 50 or len(bench) < 50:
            states[day] = None
            continue
        states[day] = app.compact(adapter.compute_state(stock, bench))
    result["signals"] = sum(value is not None for value in states.values())
    account, reason = simulate(symbol, states, series, G["dates"])
    if reason:
        result["row"] = {"ticker": symbol, "status": "blocked", "reason": reason, "common_cohort": False}
        return store(path, result)
    book = account["book"]
    first = next((fill for fill in book["fills"] if fill["kind"] == "entry"), None)
    exits = account["exits"]
    result["row"] = {
        "ticker": symbol, "status": "scored", "reason": "", "common_cohort": True,
        "seed": SEED, "start": START, "end": END, "sessions": len(G["dates"]),
        "never_entry": account["never_entry"], "first_buy": account["first_buy"],
        "first_buy_dollars": None if first is None else first["notional"],
        "first_buy_shares": None if first is None else first["shares"],
        "clone_cash": account["clone_cash"], "clone_shares": account["clone_shares"],
        "app_terminal": account["equity"][-1],
        "matched_terminal": account["matched_equity"][-1],
        "hold_terminal": account["hold"][-1],
        "app_return_account_pct": (account["equity"][-1] / app.ACCOUNT - 1) * 100,
        "matched_return_account_pct": (account["matched_equity"][-1] / app.ACCOUNT - 1) * 100,
        "hold_return_account_pct": (account["hold"][-1] / app.ACCOUNT - 1) * 100,
        "app_drawdown_pct": app.drawdown(account["equity"]),
        "matched_drawdown_pct": app.drawdown(account["matched_equity"]),
        "hold_drawdown_pct": app.drawdown(account["hold"]),
        "fills": len(book["fills"]),
        "entries": sum(fill["kind"] == "entry" for fill in book["fills"]),
        "adds": sum(fill["kind"] == "add" for fill in book["fills"]),
        "trims": sum(fill["kind"] == "trim" for fill in book["fills"]),
        "exits": sum(fill["kind"] == "exit" for fill in book["fills"]),
        "reentries": max(0, sum(fill["kind"] == "entry" for fill in book["fills"]) - 1),
        "never_reentered": bool(exits) and book["shares"] == 0 and exits[-1]["reentered"] is False,
        "helpful_exits": sum(row["label"] == "helpful" for row in exits),
        "harmful_exits": sum(row["label"] == "harmful" for row in exits),
        "same_exits": sum(row["label"] == "same" for row in exits),
        "ending_shares": book["shares"], "ending_cash": book["cash"],
        "wallet_error": account["wallet_error"],
        "matched_error": account["matched_error"],
        **{key: account[key] for key in account if key.endswith(("_dollars", "_pp"))},
    }
    for fill in book["fills"]:
        result["trades"].append({"ticker": symbol, **fill})
    result["exits"] = [{"ticker": symbol, **row} for row in exits]
    result["year_marks"] = [{"ticker": symbol, **row} for row in account["year_marks"]]
    return store(path, result)


def store(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    with temp.open("wb") as handle:
        pickle.dump(result, handle)
    temp.replace(path)
    return result


def classify(gap):
    if gap > 0.01:
        return "better"
    if gap < -0.01:
        return "worse"
    return "same"


def summarize(rows):
    scored = rows[rows.status == "scored"].copy()
    scored["never_entry"] = scored.never_entry.astype(bool)
    scored["never_reentered"] = scored.never_reentered.astype(bool)
    scored["classification"] = scored.gap_account_pp.map(classify)
    n = len(scored)
    summary = {
        "cohort": "continuous_2021_2025_common",
        "seed": SEED,
        "start": START,
        "end": END,
        "stocks": n,
        "never_entry_stocks": int(scored.never_entry.sum()) if n else 0,
        "never_reentered_stocks": int(scored.never_reentered.sum()) if n else 0,
    }
    for label in ("better", "same", "worse"):
        summary[label] = int((scored.classification == label).sum())
        summary[label + "_pct"] = 100 * summary[label] / n if n else None
    if n:
        summary["material_better_1pp"] = int((scored.gap_account_pp > 1).sum())
        summary["material_worse_1pp"] = int((scored.gap_account_pp < -1).sum())
        summary["gap_account_pp_p10"] = float(scored.gap_account_pp.quantile(0.10))
        summary["gap_account_pp_p90"] = float(scored.gap_account_pp.quantile(0.90))
    for column in (
        "gap_account_pp", "gap_stock_budget_pp", "gap_dollars",
        "initial_wait_and_size_account_pp", "subsequent_management_account_pp",
        "initial_wait_and_size_dollars", "subsequent_management_dollars",
        "initial_wait_and_size_stock_budget_pp", "subsequent_management_stock_budget_pp",
        "app_return_account_pct", "hold_return_account_pct", "matched_return_account_pct",
        "app_drawdown_pct", "hold_drawdown_pct", "matched_drawdown_pct",
    ):
        summary["mean_" + column] = float(scored[column].mean()) if n else None
        summary["median_" + column] = float(scored[column].median()) if n else None
    if n:
        summary["mean_reconciliation_error_dollars"] = float(
            summary["mean_initial_wait_and_size_dollars"]
            + summary["mean_subsequent_management_dollars"]
            - summary["mean_gap_dollars"]
        )
        entered = scored.loc[~scored.never_entry]
        summary["entered_stocks"] = int(len(entered))
        summary["median_first_buy_dollars_among_entries"] = (
            float(entered.first_buy_dollars.median()) if len(entered) else None
        )
    summary["median_note"] = (
        "Medians of the two components are not additive. Means reconcile by the dollar identity."
    )
    summary["interpretation"] = POLICY["interpretation"]
    return scored, summary


def annual_hashes():
    return {path.name: study.sha(path) for path in sorted(ANNUAL_DIR.iterdir()) if path.is_file()}


def freeze(out):
    out.mkdir(parents=True, exist_ok=True)
    entry = json.loads((ROOT / "research_artifacts/analyze-entry-validation-v1/frozen-manifest.json").read_text())
    cal, dates = sessions()
    frozen = {
        "policy": POLICY,
        "policy_sha256": study.sha(POLICY_PATH),
        "annual_artifact_sha256": annual_hashes(),
        "entry_frozen_manifest_sha256": study.sha(ROOT / "research_artifacts/analyze-entry-validation-v1/frozen-manifest.json"),
        "download_vintage": entry["download"]["downloaded_at"],
        "source_sha256": {name: study.sha(ROOT / name) for name in SOURCES},
        "sessions": len(dates),
        "decision_sessions": len(dates) + 1,
        "calendar_start": dates[0],
        "calendar_end": dates[-1],
        "year_end_marks": year_end_sessions(dates),
        "annual_window_dates_preserved": json.loads((ANNUAL_DIR / "frozen-manifest.json").read_text())["annual_windows"],
        "cache_limit": (
            "The annual cache stores scored account rows, not the completed-close decision tape. "
            "Continuous states are recomputed from the frozen price files."
        ),
        "eligibility": POLICY["common_cohort"],
    }
    study.write_json(out / "frozen-manifest.json", frozen)
    return frozen


def benchmark_context(download, dates):
    cal = study.calendar()
    rows = []
    for symbol in ("SPY", "QQQ"):
        series = study.load_series(download, symbol, cal)
        bars = app.bars_for(series, dates)
        if bars is None:
            rows.append({"symbol": symbol, "status": "blocked", "reason": "missing_session"})
            continue
        first_open = bars[dates[0]][0]
        shares = app.ACCOUNT / first_open
        cash = 0.0
        for i, day in enumerate(dates):
            open_, close, split, dividend = bars[day]
            if i:
                shares *= split
                cash += shares * dividend
        terminal = cash + shares * bars[dates[-1]][1]
        rows.append({
            "symbol": symbol, "status": "context", "start": dates[0], "end": dates[-1],
            "first_open": first_open, "terminal_from_100000": terminal,
            "account_return_pct": (terminal / app.ACCOUNT - 1) * 100,
            "note": "Supplementary matched-date buy-and-hold of the index, fully invested. Not the stock control.",
        })
    return rows


def load_cached(cache, universe, identity):
    results = {}
    for symbol in universe:
        path = Path(cache) / f"{symbol}.pickle"
        if not path.exists():
            raise FileNotFoundError("Missing cached stock result: " + symbol)
        with path.open("rb") as handle:
            saved = pickle.load(handle)
        if saved.get("identity") != identity or saved.get("ticker") != symbol:
            raise ValueError("Cached stock result does not match the compute freeze: " + symbol)
        results[symbol] = saved
    return results


def export_results(download, out, ordered, started):
    rows = pd.DataFrame([item["row"] for item in ordered])
    trades = pd.DataFrame([trade for item in ordered for trade in item["trades"]])
    exits = pd.DataFrame([row for item in ordered for row in item["exits"]])
    marks = pd.DataFrame([row for item in ordered for row in item["year_marks"]])
    scored, summary = summarize(rows)
    cal, dates = sessions()
    context = benchmark_context(download, dates)
    summary["benchmark_context"] = context
    study.write_csv(out / "stocks.csv", rows)
    study.write_csv(out / "trades.csv.gz", trades)
    study.write_csv(out / "exits.csv", exits)
    study.write_csv(out / "annual-marks.csv", marks)
    study.write_csv(out / "benchmark-context.csv", pd.DataFrame(context))
    never = scored.loc[scored.never_entry, ["ticker", "app_terminal", "matched_terminal", "hold_terminal", "gap_dollars", "gap_account_pp"]]
    study.write_csv(out / "never-entry.csv", never)
    study.write_json(out / "summary.json", summary)
    blocked = rows[rows.status != "scored"]
    if len(blocked):
        study.write_csv(out / "exclusions.csv", blocked.groupby(["reason"]).size().reset_index(name="stocks"))
    else:
        study.write_csv(out / "exclusions.csv", pd.DataFrame(columns=["reason", "stocks"]))
    study.write_csv(out / "blocked-stocks.csv", blocked)
    audit = {
        "elapsed_seconds": time.time() - started,
        "scored_stocks": int((rows.status == "scored").sum()),
        "blocked_stocks": int((rows.status != "scored").sum()),
        "never_entry_stocks": int(summary["never_entry_stocks"]),
        "signals": int(sum(item["signals"] for item in ordered)),
        "trades": int(len(trades)),
        "exits": int(len(exits)),
        "max_wallet_error_usd": float(scored.wallet_error.max()) if len(scored) else None,
        "max_matched_error_usd": float(scored.matched_error.max()) if len(scored) else None,
        "mean_reconciliation_error_dollars": summary.get("mean_reconciliation_error_dollars"),
        "blocked_reasons": {str(k): int(v) for k, v in blocked.reason.value_counts().items()} if len(blocked) else {},
    }
    study.write_json(out / "run-audit.json", audit)
    hashes = {path.name: study.sha(path) for path in sorted(out.iterdir()) if path.is_file() and path.name != "artifact-sha256.json"}
    study.write_json(out / "artifact-sha256.json", hashes)
    return audit


def run(download, out, cache, workers):
    frozen = json.loads((out / "frozen-manifest.json").read_text())
    current = {name: study.sha(ROOT / name) for name in SOURCES}
    if frozen["source_sha256"] != current or frozen["policy"] != POLICY:
        raise ValueError("Source or policy changed after freeze")
    if annual_hashes() != frozen["annual_artifact_sha256"]:
        raise ValueError("Frozen annual outputs changed")
    entry = json.loads((ROOT / "research_artifacts/analyze-entry-validation-v1/frozen-manifest.json").read_text())
    for symbol, record in entry["symbols"].items():
        if record.get("sha256") and study.sha(Path(download) / "provider" / f"{symbol}.csv") != record["sha256"]:
            raise ValueError("Frozen input changed: " + symbol)
    universe = json.loads((ROOT / "research/analyze-entry-validation-v1/universe.json").read_text())["universe"]
    identity = study.sha(out / "frozen-manifest.json")
    results = {}
    started = time.time()
    with ProcessPoolExecutor(max_workers=workers, initializer=init_worker, initargs=(str(download),)) as pool:
        futures = [
            pool.submit(run_stock, (symbol, entry["symbols"][symbol], str(cache), identity))
            for symbol in universe
        ]
        for future in as_completed(futures):
            item = future.result()
            results[item["ticker"]] = item
            print(
                f"{len(results)}/{len(universe)} {item['ticker']} signals={item['signals']} "
                f"elapsed={time.time()-started:.0f}s",
                flush=True,
            )
    ordered = [results[symbol] for symbol in sorted(results)]
    return export_results(download, out, ordered, started)


def export_cached(download, out, cache):
    frozen = json.loads((out / "frozen-manifest.json").read_text())
    if annual_hashes() != frozen["annual_artifact_sha256"]:
        raise ValueError("Frozen annual outputs changed")
    universe = json.loads((ROOT / "research/analyze-entry-validation-v1/universe.json").read_text())["universe"]
    identity = study.sha(out / "frozen-manifest.json")
    results = load_cached(cache, universe, identity)
    ordered = [results[symbol] for symbol in sorted(results)]
    audit = export_results(download, out, ordered, time.time())
    audit["elapsed_seconds"] = 9930
    audit["elapsed_note"] = "Signal computation finished in 9930 seconds before the first export failed."
    study.write_json(out / "run-audit.json", audit)
    study.write_json(out / "compute-note.json", {
        "compute_manifest_sha256": identity,
        "compute_commit": "ee19c04",
        "compute_elapsed_seconds": 9930,
        "note": (
            "Completed-close states and stock paths were computed under the frozen manifest. "
            "The first export stopped before writing results because never_entry was read as an object column. "
            "This export reads the cached stock paths and does not recompute signals or change trades."
        ),
        "export_source_sha256": study.sha(ROOT / "scripts/analyze_app_fixed_continuous.py"),
    })
    hashes = {path.name: study.sha(path) for path in sorted(out.iterdir()) if path.is_file() and path.name != "artifact-sha256.json"}
    study.write_json(out / "artifact-sha256.json", hashes)
    return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("freeze", "run", "export"))
    parser.add_argument("--download", type=Path, default=Path("/tmp/analyze-study/download"))
    parser.add_argument("--output", type=Path, default=ROOT / "research_artifacts/analyze-app-fixed-continuous-v1")
    parser.add_argument("--cache", type=Path, default=Path("/tmp/analyze-study/app-fixed-continuous-cache"))
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.command == "freeze":
        frozen = freeze(args.output)
        print(json.dumps({k: frozen[k] for k in ("sessions", "decision_sessions", "calendar_start", "calendar_end", "year_end_marks")}, indent=2))
    elif args.command == "export":
        print(json.dumps(export_cached(args.download, args.output, args.cache), indent=2))
    else:
        print(json.dumps(run(args.download, args.output, args.cache, args.workers), indent=2))


if __name__ == "__main__":
    main()
