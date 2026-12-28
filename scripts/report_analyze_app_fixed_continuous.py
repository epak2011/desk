"""Write the continuous APP_FIXED report from frozen result files."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "research_artifacts/analyze-app-fixed-continuous-v1"
DOC = ROOT / "docs/analyze-app-fixed-continuous-results.md"


def pct(count, total):
    return f"{count} ({100 * count / total:.1f}%)" if total else "0"


def num(value, digits=2):
    return "n/a" if value is None else f"{value:.{digits}f}"


def main():
    summary = json.loads((OUT / "summary.json").read_text())
    audit = json.loads((OUT / "run-audit.json").read_text())
    stocks = pd.read_csv(OUT / "stocks.csv")
    exclusions = pd.read_csv(OUT / "exclusions.csv")
    marks = pd.read_csv(OUT / "annual-marks.csv")
    exits = pd.read_csv(OUT / "exits.csv") if (OUT / "exits.csv").stat().st_size else pd.DataFrame()
    context = pd.read_csv(OUT / "benchmark-context.csv")
    never = pd.read_csv(OUT / "never-entry.csv")
    scored = stocks[stocks.status == "scored"].copy()
    scored["never_entry"] = scored.never_entry.astype(bool)
    scored["never_reentered"] = scored.never_reentered.astype(bool)
    n = int(summary["stocks"])
    entered = scored.loc[~scored.never_entry]
    never_n = int(summary["never_entry_stocks"])

    year_rows = []
    for year, frame in marks.groupby("year"):
        year_rows.append(
            "| {year} | {mark} | {app} | {matched} | {hold} | {gap} |".format(
                year=year,
                mark=frame.mark_session.iloc[0],
                app=num(frame.app_mark_gain_pct.mean()),
                matched=num(frame.matched_mark_gain_pct.mean()),
                hold=num(frame.hold_mark_gain_pct.mean()),
                gap=num(((frame.app_equity - frame.hold_equity) / 100000 * 100).mean()),
            )
        )

    exclusion_rows = ["| Reason | Stocks |", "| --- | --- |"]
    if len(exclusions):
        for row in exclusions.itertuples(index=False):
            exclusion_rows.append(f"| {row.reason} | {row.stocks} |")
    else:
        exclusion_rows.append("| none | 0 |")

    blocked = stocks[stocks.status != "scored"][["ticker", "reason"]].sort_values("ticker")
    blocked_rows = ["| Ticker | Reason |", "| --- | --- |"]
    if len(blocked):
        for row in blocked.itertuples(index=False):
            blocked_rows.append(f"| {row.ticker} | {row.reason} |")
    else:
        blocked_rows.append("| none | |")

    never_rows = ["| Ticker | APP_FIXED terminal | Entry-matched terminal | Hold terminal | Account gap (pp) |", "| --- | --- | --- | --- | --- |"]
    if len(never):
        for row in never.sort_values("ticker").itertuples(index=False):
            never_rows.append(
                f"| {row.ticker} | {num(row.app_terminal)} | {num(row.matched_terminal)} | {num(row.hold_terminal)} | {num(row.gap_account_pp)} |"
            )
    else:
        never_rows.append("| none | | | | |")

    exit_help = int((exits.label == "helpful").sum()) if len(exits) else 0
    exit_harm = int((exits.label == "harmful").sum()) if len(exits) else 0
    exit_same = int((exits.label == "same").sum()) if len(exits) else 0
    context_lines = []
    for row in context.itertuples(index=False):
        context_lines.append(
            f"- {row.symbol}: matched-date fully invested buy-and-hold account return {num(row.account_return_pct)}% from {row.start} open to {row.end} close."
        )

    text = f"""# Continuous APP_FIXED results, 2021–2025

This is `analyze-app-fixed-continuous-v1`, a separately labeled continuous account. It is not an annual reset, not an exact archived reproduction, and not a record of personal trades. Frozen annual outputs in `research_artifacts/analyze-app-fixed-v1/` are unchanged. Several of those annual windows are 252 sessions and extend into early January, so they remain dated by their exact endpoints rather than as pure calendar-year returns.

On the continuous common cohort, **{summary['better']} of {n} stocks ({summary['better_pct']:.1f}%)** finished above the same-stock 25% holding control, {summary['same']} were the same, and **{summary['worse']} ({summary['worse_pct']:.1f}%)** finished below it. The median account gap was **{num(summary['median_gap_account_pp'])} percentage points**. The mean account gap was **{num(summary['mean_gap_account_pp'])} percentage points**.

The account runs from the 2021-01-04 open through the 2025-12-31 close. The seed decision uses the 2020-12-31 close. Cash yield and external costs are zero. Thresholds, sizing defaults, the one-third trim, and the saved-stop convention are the same as `analyze-app-fixed-current-v1`.

## Controls

- Holding control: buy $25,000 of the same stock at the 2021-01-04 open and hold $75,000 cash.
- Entry-matched hold: stay in $100,000 cash until APP_FIXED's first buy. At that open, clone the post-fill cash and shares, including the first-fill size. Never trade afterward. Splits and dividends still apply.
- Never-entry: if APP_FIXED never buys, the entry-matched account stays at $100,000 cash and the stock stays in the denominator.

## Decomposition

Dollar identity, checked on every scored stock:

`APP_FIXED terminal − holding-control terminal = (entry-matched terminal − holding-control terminal) + (APP_FIXED terminal − entry-matched terminal)`

The first difference is the combined effect of waiting and the first-buy size. The second difference is subsequent management after that clone: later adds, trims, exits, and reentries. This is an accounting identity for the named convention. It is not a causal proof that waiting, sizing, or later management independently caused the gap. Waiting while partly in cash is not a pure timing effect.

| Component | Mean dollars | Median dollars | Mean account pp | Median account pp | Mean stock-budget pp | Median stock-budget pp |
| --- | --- | --- | --- | --- | --- | --- |
| Initial wait and size | {num(summary['mean_initial_wait_and_size_dollars'])} | {num(summary['median_initial_wait_and_size_dollars'])} | {num(summary['mean_initial_wait_and_size_account_pp'])} | {num(summary['median_initial_wait_and_size_account_pp'])} | {num(summary['mean_initial_wait_and_size_stock_budget_pp'])} | {num(summary['median_initial_wait_and_size_stock_budget_pp'])} |
| Subsequent management | {num(summary['mean_subsequent_management_dollars'])} | {num(summary['median_subsequent_management_dollars'])} | {num(summary['mean_subsequent_management_account_pp'])} | {num(summary['median_subsequent_management_account_pp'])} | {num(summary['mean_subsequent_management_stock_budget_pp'])} | {num(summary['median_subsequent_management_stock_budget_pp'])} |
| Full APP_FIXED gap | {num(summary['mean_gap_dollars'])} | {num(summary['median_gap_dollars'])} | {num(summary['mean_gap_account_pp'])} | {num(summary['median_gap_account_pp'])} | {num(summary['mean_gap_stock_budget_pp'])} | {num(summary['median_gap_stock_budget_pp'])} |

Mean dollars reconcile. The mean reconciliation error is {summary['mean_reconciliation_error_dollars']:.3e} dollars. Medians are shown separately and are not added.

Account percentage points use $100,000. Stock-budget percentage points use the original $25,000 budget. Same means within ±0.01 account percentage points. {summary['material_better_1pp']} stocks had an account gap above +1 point and {summary['material_worse_1pp']} had a gap below −1 point.

Among stocks that entered, the median first-buy notional was ${num(summary['median_first_buy_dollars_among_entries'])}. Entered stocks: {summary['entered_stocks']}. Never-entry stocks: {never_n}.

## Never-entry cases

{never_n} common-cohort stocks never received an APP_FIXED buy. Their entry-matched accounts remain cash.

{chr(10).join(never_rows)}

## Continuous marks

These are mark-to-mark gains of the uninterrupted account, measured at each year's last session. They are not annual-reset returns.

| Year | Mark session | Mean APP_FIXED gain (%) | Mean entry-matched gain (%) | Mean hold gain (%) | Mean account gap vs hold (pp) |
| --- | --- | --- | --- | --- | --- |
{chr(10).join(year_rows)}

Mean APP_FIXED account return over the full continuous period: {num(summary['mean_app_return_account_pct'])}%. Mean holding-control return: {num(summary['mean_hold_return_account_pct'])}%. Mean entry-matched return: {num(summary['mean_matched_return_account_pct'])}%. Mean APP_FIXED daily drawdown: {num(summary['mean_app_drawdown_pct'])}%. Mean holding-control drawdown: {num(summary['mean_hold_drawdown_pct'])}%.

## Management activity

| Stocks | Entries | Adds | Trims | Exits | Reentries | Never reentered | Helpful exits | Harmful exits | Same exits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| {n} | {int(scored.entries.sum())} | {int(scored.adds.sum())} | {int(scored.trims.sum())} | {int(scored.exits.sum())} | {int(scored.reentries.sum())} | {int(scored.never_reentered.sum())} | {exit_help} | {exit_harm} | {exit_same} |

An exit is labeled helpful or harmful by comparing the sale proceeds with holding those sold shares until the next reentry open, or until the 2025-12-31 close if the account never reentered. That label is conditional on the dates this policy chose. It is not a causal exit effect.

## Coverage

The common cohort requires a computable seed state on 2020-12-31 and complete prices and states through 2025-12-31. Later listings and missing sessions stay out of the headline denominator and are listed below. Unavailable source files are not replaced.

{chr(10).join(exclusion_rows)}

{chr(10).join(blocked_rows)}

## Benchmark context

Same-stock holding remains the control. SPY and QQQ are supplementary matched-date context only.

{chr(10).join(context_lines)}

## Verification

- Transition fixtures cover the decomposition identity, first-buy clone, never-entry cash, clone-day split and dividend, and helpful versus harmful exit labels.
- Independent wallets rebuilt every scored APP_FIXED path. Maximum difference ${audit['max_wallet_error_usd']}.
- Entry-matched wallets rebuilt from the cloned first-buy cash and shares. Maximum difference ${audit['max_matched_error_usd']}.
- {audit['signals']} completed-close states were computed with the current adapter from the frozen price vintage.
- The annual cache stores account rows, not the decision tape, so these continuous states were recomputed from the same frozen files.
- Input vintage: see the continuous frozen manifest.

## Files

- [Policy](../research/analyze-app-fixed-continuous-v1/policy.json)
- [Frozen manifest](../research_artifacts/analyze-app-fixed-continuous-v1/frozen-manifest.json)
- [Summary](../research_artifacts/analyze-app-fixed-continuous-v1/summary.json)
- [Stocks](../research_artifacts/analyze-app-fixed-continuous-v1/stocks.csv)
- [Never-entry cases](../research_artifacts/analyze-app-fixed-continuous-v1/never-entry.csv)
- [Trades](../research_artifacts/analyze-app-fixed-continuous-v1/trades.csv.gz)
- [Exit intervals](../research_artifacts/analyze-app-fixed-continuous-v1/exits.csv)
- [Annual marks](../research_artifacts/analyze-app-fixed-continuous-v1/annual-marks.csv)

Raw daily prices are not committed.
"""
    DOC.write_text(text)
    print(DOC)


if __name__ == "__main__":
    main()
