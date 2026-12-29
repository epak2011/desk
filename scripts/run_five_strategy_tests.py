"""Replay the five frozen published ETF adaptations on a new price vintage."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "published_suite"))
import run_suite

PROTOCOL_PATH = ROOT / "research/five-strategy-tests-v1/protocol.json"
PROTOCOL = json.loads(PROTOCOL_PATH.read_text())
OUT = ROOT / "research_artifacts/five-strategy-tests-v1"
DOWNLOAD = Path("/tmp/five-strategy-tests/provider")
RULE_SOURCE = ROOT / "scripts/published_suite/run_suite.py"
PRIOR_ARTIFACT = ROOT / "research_artifacts/published-suite-v1.json.gz"
PRIOR_MANIFEST = ROOT / "research_artifacts/published-suite-v1.manifest.json"
DRAWDOWN_BASIS = (
    "Daily closing mark. The running peak starts at the $10,000 initial capital. "
    "Intraday lows are omitted. This is not a month-end drawdown."
)
COVERAGE = {
    "first_session": "2008-01-02",
    "last_session": "2025-12-31",
    "completed_years": "2008 through 2025",
    "partial_2026": (
        "Not included. The retained daily source ends on 2025-12-31, "
        "so this run is not current through 2026."
    ),
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def download() -> dict:
    DOWNLOAD.mkdir(parents=True, exist_ok=True)
    manifest = {
        "downloaded_at": datetime.now(timezone.utc).isoformat(),
        "source": PROTOCOL["download"]["source"],
        "start": PROTOCOL["download"]["start"],
        "end_exclusive": PROTOCOL["download"]["end_exclusive"],
        "yfinance_version": yf.__version__,
        "files": {},
        "failed": {},
    }
    for ticker in PROTOCOL["download"]["tickers"]:
        try:
            frame = yf.Ticker(ticker).history(
                start=PROTOCOL["download"]["start"],
                end=PROTOCOL["download"]["end_exclusive"],
                auto_adjust=False,
                actions=True,
                repair=False,
                raise_errors=True,
                timeout=40,
            )
            if frame.empty or frame[["Open", "Close", "Adj Close"]].isna().any().any():
                raise ValueError("empty or incomplete history")
            frame.index = frame.index.tz_localize(None).normalize()
            frame.index.name = "Date"
            if frame.index.max() > pd.Timestamp("2025-12-31"):
                raise ValueError("download includes a session after 2025-12-31")
            path = DOWNLOAD / f"{ticker}.csv"
            frame.to_csv(path)
            manifest["files"][ticker] = {
                "sha256": sha(path),
                "rows": int(len(frame)),
                "start": str(frame.index[0].date()),
                "end": str(frame.index[-1].date()),
            }
        except Exception as exc:  # noqa: BLE001 — record the provider failure and continue
            manifest["failed"][ticker] = str(exc)
    write_json(OUT / "download-manifest.json", manifest)
    return manifest


def load_prices(manifest: dict):
    closes, opens = {}, {}
    for ticker, record in manifest["files"].items():
        path = DOWNLOAD / f"{ticker}.csv"
        if sha(path) != record["sha256"]:
            raise ValueError("Downloaded file changed: " + ticker)
        frame = pd.read_csv(path, index_col="Date", parse_dates=True)
        if not frame.index.is_unique or not frame.index.is_monotonic_increasing:
            raise ValueError("Bad date index: " + ticker)
        closes[ticker] = frame["Adj Close"]
        opens[ticker] = frame["Open"] * frame["Adj Close"] / frame["Close"]
    return pd.DataFrame(closes), pd.DataFrame(opens)


def independent_terminal(rule, opens, closes, start, end, cache) -> float:
    """Rebuild terminal wealth from target weights, opens, and closes."""
    dates = closes.loc[start:end].index
    symbols = list(closes.columns)
    shares = {symbol: 0.0 for symbol in symbols}
    cash = float(PROTOCOL["capital_usd"])
    for i, day in enumerate(dates):
        equity_open = cash + sum(shares[symbol] * float(opens.at[day, symbol]) for symbol in symbols if shares[symbol])
        idx = closes.index.get_loc(day)
        first = i == 0 or closes.index[idx - 1].month != day.month
        if first:
            signal = closes.index[idx - 1]
            key = (rule, str(signal.date()))
            if key not in cache:
                cache[key] = run_suite.allocation(rule, closes.loc[:signal])
            weights = cache[key]
            if min(weights.values()) < 0 or sum(weights.values()) > 1 + 1e-8:
                raise AssertionError("Invalid weights for " + rule)
            shares = {symbol: 0.0 for symbol in symbols}
            cash = equity_open
            for symbol, weight in weights.items():
                price = float(opens.at[day, symbol])
                shares[symbol] = equity_open * weight / price
                cash -= equity_open * weight
        cash_close = cash + sum(shares[symbol] * float(closes.at[day, symbol]) for symbol in symbols if shares[symbol])
        if i == len(dates) - 1:
            return float(cash_close)
    raise AssertionError("Empty window")


def classify(gap: float) -> str:
    if gap > PROTOCOL["classification"]["same_tolerance_pp"]:
        return "better"
    if gap < -PROTOCOL["classification"]["same_tolerance_pp"]:
        return "worse"
    return "same"


def year_rows(strategy_annual, control_annual, strategy_id, control_id, window):
    rows = []
    for left, right in zip(strategy_annual, control_annual):
        if left["year"] != right["year"]:
            raise AssertionError("Year mismatch")
        gap = left["return_pct"] - right["return_pct"]
        rows.append({
            "window": window,
            "strategy": strategy_id,
            "control": control_id,
            "year": left["year"],
            "strategy_return_pct": left["return_pct"],
            "control_return_pct": right["return_pct"],
            "gap_pp": gap,
            "classification": classify(gap),
        })
    return rows


def pack(rows):
    gaps = [row["gap_pp"] for row in rows]
    n = len(rows)
    counts = {label: sum(row["classification"] == label for row in rows) for label in ("better", "same", "worse")}
    return {
        "years": n,
        **counts,
        "better_pct": 100 * counts["better"] / n if n else None,
        "same_pct": 100 * counts["same"] / n if n else None,
        "worse_pct": 100 * counts["worse"] / n if n else None,
        "mean_gap_pp": float(np.mean(gaps)) if n else None,
        "median_gap_pp": float(np.median(gaps)) if n else None,
    }


def needed(rule: str) -> list[str]:
    if rule in run_suite.REQUIRED:
        return list(run_suite.REQUIRED[rule])
    raise KeyError(rule)


def run(manifest: dict) -> dict:
    if sha(PRIOR_ARTIFACT) != json.loads((ROOT / "research/five-strategy-tests-v1/prior-artifact.json").read_text())["published_suite_sha256"]:
        raise ValueError("Prior published-suite artifact changed")
    closes, opens = load_prices(manifest)
    opens = opens.reindex(closes.index)
    cache = {}
    annual_rows = []
    summaries = []
    blocked = []
    checks = []
    windows = [PROTOCOL["primary_window"], *PROTOCOL["separate_windows"]]
    for window in windows:
        start, end = window["start"], window["end"]
        for strategy in PROTOCOL["strategies"]:
            rule = strategy["id"]
            control = strategy["hold_control"]
            missing = [ticker for ticker in needed(rule) + needed(control) + ["SPY", "QQQ"] if ticker not in manifest["files"]]
            if missing:
                blocked.append({"window": window["label"], "strategy": rule, "missing": missing})
                continue
            strategy_run = run_suite.replay(rule, opens, closes, start, end, cache)
            control_run = run_suite.replay(control, opens, closes, start, end, cache)
            spy_run = run_suite.replay("SPY", opens, closes, start, end, cache)
            qqq_run = run_suite.replay("QQQ", opens, closes, start, end, cache)
            strategy_stats = run_suite.stats(strategy_run)
            control_stats = run_suite.stats(control_run)
            spy_stats = run_suite.stats(spy_run)
            qqq_stats = run_suite.stats(qqq_run)
            rebuilt = independent_terminal(rule, opens, closes, start, end, cache)
            control_rebuilt = independent_terminal(control, opens, closes, start, end, cache)
            spy_rebuilt = independent_terminal("SPY", opens, closes, start, end, cache)
            qqq_rebuilt = independent_terminal("QQQ", opens, closes, start, end, cache)
            strategy_error = abs(rebuilt - strategy_stats["final_value"])
            control_error = abs(control_rebuilt - control_stats["final_value"])
            spy_error = abs(spy_rebuilt - spy_stats["final_value"])
            qqq_error = abs(qqq_rebuilt - qqq_stats["final_value"])
            if max(strategy_error, control_error, spy_error, qqq_error) > 0.01:
                raise AssertionError(
                    f"Ledger mismatch {rule} {window['label']}: "
                    f"{strategy_error} {control_error} {spy_error} {qqq_error}"
                )
            if pd.Timestamp(strategy_stats["end"]) > pd.Timestamp("2025-12-31"):
                raise AssertionError("Scored window includes a partial 2026 session")
            checks.append({
                "window": window["label"],
                "strategy": rule,
                "strategy_terminal_error_usd": strategy_error,
                "matched_hold_terminal_error_usd": control_error,
                "spy_terminal_error_usd": spy_error,
                "qqq_terminal_error_usd": qqq_error,
            })
            vs_hold = year_rows(strategy_stats["annual"], control_stats["annual"], rule, control, window["label"])
            vs_spy = year_rows(strategy_stats["annual"], spy_stats["annual"], rule, "SPY", window["label"])
            vs_qqq = year_rows(strategy_stats["annual"], qqq_stats["annual"], rule, "QQQ", window["label"])
            annual_rows.extend(vs_hold)
            if control != "SPY":
                annual_rows.extend(vs_spy)
            annual_rows.extend(vs_qqq)
            summaries.append({
                "window": window["label"],
                "strategy": rule,
                "name": strategy["name"],
                "hold_control": control,
                "start": strategy_stats["start"],
                "end": strategy_stats["end"],
                "strategy_final_value": strategy_stats["final_value"],
                "hold_final_value": control_stats["final_value"],
                "spy_final_value": spy_stats["final_value"],
                "qqq_final_value": qqq_stats["final_value"],
                "strategy_cagr_pct": strategy_stats["cagr_pct"],
                "hold_cagr_pct": control_stats["cagr_pct"],
                "spy_cagr_pct": spy_stats["cagr_pct"],
                "qqq_cagr_pct": qqq_stats["cagr_pct"],
                "strategy_max_drawdown_pct": strategy_stats["max_drawdown_pct"],
                "hold_max_drawdown_pct": control_stats["max_drawdown_pct"],
                "spy_max_drawdown_pct": spy_stats["max_drawdown_pct"],
                "qqq_max_drawdown_pct": qqq_stats["max_drawdown_pct"],
                "drawdown_basis": DRAWDOWN_BASIS,
                "vs_hold": pack(vs_hold),
                "vs_spy": pack(vs_spy),
                "vs_qqq": pack(vs_qqq),
            })
    # Causality spot check on the downloaded closes, without using later prices.
    cut = pd.Timestamp("2019-12-31")
    poisoned = closes.copy()
    poisoned.loc[poisoned.index > cut] *= 1000
    for strategy in PROTOCOL["strategies"]:
        rule = strategy["id"]
        if any(ticker not in closes.columns for ticker in needed(rule)):
            continue
        left = run_suite.allocation(rule, closes.loc[:cut])
        right = run_suite.allocation(rule, poisoned.loc[:cut])
        if left != right:
            raise AssertionError("Future prices changed the signal: " + rule)
    result = {
        "study_id": PROTOCOL["study_id"],
        "protocol_sha256": sha(PROTOCOL_PATH),
        "rule_source_sha256": sha(RULE_SOURCE),
        "download_vintage": manifest["downloaded_at"],
        "download_failed": manifest["failed"],
        "summaries": summaries,
        "blocked": blocked,
        "accounting_checks": checks,
        "max_terminal_error_usd": max(
            (
                max(
                    row["strategy_terminal_error_usd"],
                    row["matched_hold_terminal_error_usd"],
                    row["spy_terminal_error_usd"],
                    row["qqq_terminal_error_usd"],
                )
                for row in checks
            ),
            default=None,
        ),
        "coverage": COVERAGE,
        "drawdown_basis": DRAWDOWN_BASIS,
        "comparison_names": {
            "matched_hold": "Each strategy versus its protocol hold control",
            "spy": "Each strategy versus SPY buy and hold",
            "qqq": "Each strategy versus QQQ buy and hold",
        },
    }
    pd.DataFrame(annual_rows).to_csv(OUT / "annual-gaps.csv", index=False)
    pd.DataFrame([
        {
            "window": row["window"],
            "strategy": row["strategy"],
            "hold_control": row["hold_control"],
            "start": row["start"],
            "end": row["end"],
            "strategy_final_value": row["strategy_final_value"],
            "hold_final_value": row["hold_final_value"],
            "spy_final_value": row["spy_final_value"],
            "qqq_final_value": row["qqq_final_value"],
            "strategy_cagr_pct": row["strategy_cagr_pct"],
            "hold_cagr_pct": row["hold_cagr_pct"],
            "hold_better": row["vs_hold"]["better"],
            "hold_same": row["vs_hold"]["same"],
            "hold_worse": row["vs_hold"]["worse"],
            "hold_years": row["vs_hold"]["years"],
            "hold_mean_gap_pp": row["vs_hold"]["mean_gap_pp"],
            "hold_median_gap_pp": row["vs_hold"]["median_gap_pp"],
            "spy_better": row["vs_spy"]["better"],
            "spy_same": row["vs_spy"]["same"],
            "spy_worse": row["vs_spy"]["worse"],
            "spy_mean_gap_pp": row["vs_spy"]["mean_gap_pp"],
            "spy_median_gap_pp": row["vs_spy"]["median_gap_pp"],
            "qqq_better": row["vs_qqq"]["better"],
            "qqq_same": row["vs_qqq"]["same"],
            "qqq_worse": row["vs_qqq"]["worse"],
            "qqq_mean_gap_pp": row["vs_qqq"]["mean_gap_pp"],
            "qqq_median_gap_pp": row["vs_qqq"]["median_gap_pp"],
            "strategy_max_drawdown_pct": row["strategy_max_drawdown_pct"],
            "hold_max_drawdown_pct": row["hold_max_drawdown_pct"],
            "spy_max_drawdown_pct": row["spy_max_drawdown_pct"],
            "qqq_max_drawdown_pct": row["qqq_max_drawdown_pct"],
            "drawdown_basis": row["drawdown_basis"],
        }
        for row in summaries
    ]).to_csv(OUT / "summary.csv", index=False)
    write_json(OUT / "summary.json", result)
    write_json(OUT / "ledger-audit.json", {
        "method": "Independent cash-and-share ledger rebuilt from target weights, adjusted opens, and adjusted closes.",
        "tolerance_usd": 0.01,
        "drawdown_basis": DRAWDOWN_BASIS,
        "coverage": COVERAGE,
        "checks": checks,
        "max_terminal_error_usd": result["max_terminal_error_usd"],
        "passed": result["max_terminal_error_usd"] is not None and result["max_terminal_error_usd"] <= 0.01,
    })
    archived = json.loads((OUT / "archived-2008-2025" / "summary.json").read_text())
    archived_rows = {(row["window"], row["strategy"]): row for row in archived["summaries"]}
    for row in summaries:
        prior = archived_rows[(row["window"], row["strategy"])]
        for key in ("strategy_final_value", "hold_final_value", "spy_final_value"):
            if abs(row[key] - prior[key]) > 1e-6:
                raise AssertionError(f"Archived {key} changed for {row['strategy']} {row['window']}")
        if row["vs_hold"] != prior["vs_hold"] or row["vs_spy"] != prior["vs_spy"]:
            raise AssertionError(f"Archived comparison counts changed for {row['strategy']} {row['window']}")
    return result


def freeze_prior() -> None:
    write_json(ROOT / "research/five-strategy-tests-v1/prior-artifact.json", {
        "published_suite_sha256": sha(PRIOR_ARTIFACT),
        "published_suite_manifest_sha256": sha(PRIOR_MANIFEST),
        "note": "Recorded before the new vintage returns. The prior artifact is not rewritten.",
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("freeze-prior", "download", "run"))
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if args.command == "freeze-prior":
        freeze_prior()
        print(json.dumps(json.loads((ROOT / "research/five-strategy-tests-v1/prior-artifact.json").read_text()), indent=2))
    elif args.command == "download":
        print(json.dumps(download(), indent=2))
    else:
        manifest = json.loads((OUT / "download-manifest.json").read_text())
        result = run(manifest)
        print(json.dumps({
            "blocked": result["blocked"],
            "failed": result["download_failed"],
            "max_terminal_error_usd": result["max_terminal_error_usd"],
            "primary": [row for row in result["summaries"] if row["window"] == "common_completed"],
        }, indent=2))


if __name__ == "__main__":
    main()
