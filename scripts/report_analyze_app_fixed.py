"""Write the current-adapter APP_FIXED results report from exported counts."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def fmt(value, digits=2):
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value):,.{digits}f}"


def markdown(headers, rows):
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "research_artifacts/analyze-app-fixed-v1")
    parser.add_argument("--doc", type=Path, default=ROOT / "docs/analyze-app-fixed-results.md")
    args = parser.parse_args()
    out = args.output
    summary = pd.read_csv(out / "summary.csv", dtype={"year": str})
    audit = json.loads((out / "run-audit.json").read_text())
    frozen = json.loads((out / "frozen-manifest.json").read_text())
    annual = pd.read_csv(out / "annual.csv")
    scored = annual[annual.status == "scored"]

    rows = []
    for record in summary.to_dict("records"):
        rows.append([
            record["cohort"], record["year"], int(record["stocks"]),
            f"{int(record['better'])} ({fmt(record['better_pct'], 1)}%)",
            f"{int(record['same'])} ({fmt(record['same_pct'], 1)}%)",
            f"{int(record['worse'])} ({fmt(record['worse_pct'], 1)}%)",
            fmt(record["mean_gap_account_pp"]), fmt(record["median_gap_account_pp"]),
            fmt(record["mean_gap_stock_budget_pp"]), fmt(record["median_gap_stock_budget_pp"]),
        ])
    primary = summary[summary.cohort == "common_2021_2024"].iloc[0]
    diagnostics = []
    for year, group in scored.groupby("year"):
        diagnostics.append([
            int(year), len(group), fmt(group.strategy_return_account_pct.mean()),
            fmt(group.control_return_account_pct.mean()),
            fmt(group.strategy_drawdown_pct.mean()), fmt(group.control_drawdown_pct.mean()),
            int(group.trims.sum()), int(group.exits.sum()), int(group.entries.sum()),
            int(group.adds.sum()), int(group.canceled_buys.sum()),
        ])
    windows = [[w["year"], w["seed"], w["start"], w["end"], "yes" if w["mature"] else "no"]
               for w in frozen["annual_windows"]]
    blocked = [[reason, count] for reason, count in audit["blocked_reasons"].items()]
    text = f"""# Current-adapter APP_FIXED annual results

On the common 2021–2024 cohort, **{int(primary.better)} of {int(primary.stocks)} stocks ({fmt(primary.better_pct, 1)}%)** had a higher average annual account return than the same-stock 25% holding control, {int(primary.same)} were the same, and **{int(primary.worse)} ({fmt(primary.worse_pct, 1)}%)** were worse. The median account gap was **{fmt(primary.median_gap_account_pp)} percentage points**. The median gap relative to the original $25,000 stock budget was **{fmt(primary.median_gap_stock_budget_pp)} percentage points**.

This is `analyze-app-fixed-current-v1`: the current shared Analyze adapter plus the archived APP_FIXED execution interpretation. It is not an exact reproduction of the archived November 2026 dataset, historical receipts, or personal trades. The entry-only study is unchanged. Cash yield and external costs are zero. The 2025 annual reset is not scored because its 252nd session is 2026-01-05, after the frozen download.

## Method

Each annual account starts with $100,000. The control buys $25,000 of the same stock at the first session open and holds $75,000 in cash. APP_FIXED sizes entries and adds with the portfolio function: starter, normal, and full are 25%, 50%, and 100% of the 25% position cap, subject to the 1% stop-risk limit. A missing advisory size uses the starter fallback.

Holding advice outranks a new buy. Exit sells the whole position at the next open. Take profit or Trim sells one third once per position and raises the stop to at least weighted average entry. Raise stop moves the saved stop up to that average and never lowers it. A buy is canceled if the planned stop is missing or not below the next open. Splits adjust shares, average entry, stop, and target. Dividends are credited to cash on the ex-date. The endpoint is a closing mark, not a sale.

Account gap = (strategy terminal value − control terminal value) / $100,000 × 100. Stock-budget gap = the same dollar difference / $25,000 × 100. A stock is classified by the equal average of its available annual account gaps. Same means within ±0.01 account percentage points.

## Annual windows

{markdown(["Year", "Seed close", "Start", "End", "Scored"], windows)}

## Stock outcomes

{markdown(["Cohort", "Year", "Stocks", "Better", "Same", "Worse", "Mean account gap", "Median account gap", "Mean stock-budget gap", "Median stock-budget gap"], rows)}

`common_2021_2024` includes only stocks scored in every mature year. `annual_available` includes every stock scored in that year. `annual_common` restricts each year to the common cohort.

## Management activity

{markdown(["Year", "Stocks", "Mean strategy return (%)", "Mean control return (%)", "Mean strategy drawdown (%)", "Mean control drawdown (%)", "Trims", "Exits", "Entries", "Adds", "Canceled buys"], diagnostics)}

Returns and drawdowns are averages of annual account percentages. Drawdown uses daily closing marks.

## Coverage

{markdown(["Blocked stock-year reason", "Count"], blocked) if blocked else "No blocked stock-years."}

Unavailable source files remain excluded: AES, FDXF, HOLX, HONA, HUBB, TECH, and VYLR. No replacement prices were filled in.

## Verification

- Transition fixtures cover entry and add, invalid opening-stop cancellation, one trim plus break-even raise, saved-stop and structural exits, reentry, splits, dividends, and the closing mark.
- Independent wallets rebuilt {audit['scored_stock_years']:,} scored stock-years from the fill ledger. Maximum difference ${audit['max_wallet_error_usd']:.2e}.
- {audit['signals']:,} completed-close states were computed with the current adapter.
- Input files match the entry-study freeze downloaded at {frozen['download_vintage']}.

## Files

- [Policy](../research/analyze-app-fixed-v1/policy.json)
- [Summary counts](../research_artifacts/analyze-app-fixed-v1/summary.json)
- [Annual rows](../research_artifacts/analyze-app-fixed-v1/annual.csv)
- [Common-cohort stocks](../research_artifacts/analyze-app-fixed-v1/stocks.csv)
- [Trades](../research_artifacts/analyze-app-fixed-v1/trades.csv.gz)

Raw daily prices are not committed.
"""
    args.doc.write_text(text)


if __name__ == "__main__":
    main()
