# Current-adapter APP_FIXED annual results

On the common 2021–2024 cohort, **67 of 483 stocks (13.9%)** had a higher average annual account return than the same-stock 25% holding control, 1 were the same, and **415 (85.9%)** were worse. The median account gap was **-2.44 percentage points**. The median gap relative to the original $25,000 stock budget was **-9.74 percentage points**.

This is `analyze-app-fixed-current-v1`: the current shared Analyze adapter plus the archived APP_FIXED execution interpretation. It is not an exact reproduction of the archived November 2026 dataset, historical receipts, or personal trades. The entry-only study is unchanged. Cash yield and external costs are zero. The 2025 annual reset is not scored because its 252nd session is 2026-01-05, after the frozen download.

## Method

Each annual account starts with $100,000. The control buys $25,000 of the same stock at the first session open and holds $75,000 in cash. APP_FIXED sizes entries and adds with the portfolio function: starter, normal, and full are 25%, 50%, and 100% of the 25% position cap, subject to the 1% stop-risk limit. A missing advisory size uses the starter fallback.

Holding advice outranks a new buy. Exit sells the whole position at the next open. Take profit or Trim sells one third once per position and raises the stop to at least weighted average entry. Raise stop moves the saved stop up to that average and never lowers it. A buy is canceled if the planned stop is missing or not below the next open. Splits adjust shares, average entry, stop, and target. Dividends are credited to cash on the ex-date. The endpoint is a closing mark, not a sale.

Account gap = (strategy terminal value − control terminal value) / $100,000 × 100. Stock-budget gap = the same dollar difference / $25,000 × 100. A stock is classified by the equal average of its available annual account gaps. Same means within ±0.01 account percentage points.

## Annual windows

Each scored window is 252 sessions. The 2022 window ends on 2023-01-03 and the 2023 window ends on 2024-01-03. Those rows keep these exact dates and are not pure calendar-year returns. The frozen annual numbers below are unchanged.

| Year | Seed close | Start | End | Scored |
| --- | --- | --- | --- | --- |
| 2021 | 2020-12-31 | 2021-01-04 | 2021-12-31 | yes |
| 2022 | 2021-12-31 | 2022-01-03 | 2023-01-03 | yes |
| 2023 | 2022-12-30 | 2023-01-03 | 2024-01-03 | yes |
| 2024 | 2023-12-29 | 2024-01-02 | 2024-12-31 | yes |
| 2025 | 2024-12-31 | 2025-01-02 | 2026-01-05 | no |

## Stock outcomes

| Cohort | Year | Stocks | Better | Same | Worse | Mean account gap | Median account gap | Mean stock-budget gap | Median stock-budget gap |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| common_2021_2024 | 2021-2024 | 483 | 67 (13.9%) | 1 (0.2%) | 415 (85.9%) | -2.83 | -2.44 | -11.30 | -9.74 |
| annual_available | 2021 | 483 | 56 (11.6%) | 0 (0.0%) | 427 (88.4%) | -5.11 | -4.33 | -20.45 | -17.33 |
| annual_common | 2021 | 483 | 56 (11.6%) | 0 (0.0%) | 427 (88.4%) | -5.11 | -4.33 | -20.45 | -17.33 |
| annual_available | 2022 | 489 | 298 (60.9%) | 0 (0.0%) | 191 (39.1%) | 1.58 | 1.36 | 6.32 | 5.43 |
| annual_common | 2022 | 483 | 293 (60.7%) | 0 (0.0%) | 190 (39.3%) | 1.45 | 1.33 | 5.80 | 5.33 |
| annual_available | 2023 | 490 | 121 (24.7%) | 0 (0.0%) | 369 (75.3%) | -4.68 | -3.22 | -18.73 | -12.88 |
| annual_common | 2023 | 483 | 120 (24.8%) | 0 (0.0%) | 363 (75.2%) | -4.41 | -3.20 | -17.65 | -12.81 |
| annual_available | 2024 | 492 | 122 (24.8%) | 0 (0.0%) | 370 (75.2%) | -3.58 | -3.02 | -14.30 | -12.08 |
| annual_common | 2024 | 483 | 121 (25.1%) | 0 (0.0%) | 362 (74.9%) | -3.23 | -3.01 | -12.91 | -12.04 |

`common_2021_2024` includes only stocks scored in every mature year. `annual_available` includes every stock scored in that year. `annual_common` restricts each year to the common cohort.

## Management activity

| Year | Stocks | Mean strategy return (%) | Mean control return (%) | Mean strategy drawdown (%) | Mean control drawdown (%) | Trims | Exits | Entries | Adds | Canceled buys |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2021 | 483 | 2.50 | 7.61 | -3.07 | -5.75 | 1055 | 1456 | 1784 | 3915 | 14 |
| 2022 | 489 | -0.95 | -2.53 | -3.09 | -9.18 | 1061 | 2090 | 2358 | 3688 | 43 |
| 2023 | 490 | 0.82 | 5.50 | -2.67 | -6.96 | 1076 | 1557 | 1922 | 3887 | 21 |
| 2024 | 492 | 2.02 | 5.59 | -3.02 | -6.27 | 1008 | 1506 | 1784 | 3814 | 33 |

Returns and drawdowns are averages of annual account percentages. Drawdown uses daily closing marks.

## Coverage

| Blocked stock-year reason | Count |
| --- | --- |
| annual_window_not_mature_in_frozen_vintage | 497 |
| missing_seed_state | 34 |

Unavailable source files remain excluded: AES, FDXF, HOLX, HONA, HUBB, TECH, and VYLR. No replacement prices were filled in. A missing seed state means the stock did not yet have 50 completed bars in the two-year window on that year's seed close. Those later listings are omitted from that year and from the common cohort.

The earlier archived zero-yield annual study reported 11.55%, 60.90%, 25.00%, and 24.90% of stocks better in 2021–2024. This run is close to those figures and is not an exact replication: the provider vintage, adapter, and eligible stock counts differ. The earlier lagged-yield results stay separate.

## Verification

- Transition fixtures cover entry and add, invalid opening-stop cancellation, one trim plus break-even raise, saved-stop and structural exits, reentry, splits, dividends, and the closing mark.
- Independent wallets rebuilt 1,954 scored stock-years from the fill ledger. Maximum difference $0.00e+00.
- 493,215 completed-close states were computed with the current adapter.
- Input files match the entry-study freeze downloaded at 2026-12-27T19:55:48.209200+00:00.

## Files

- [Policy](../research/analyze-app-fixed-v1/policy.json)
- [Summary counts](../research_artifacts/analyze-app-fixed-v1/summary.json)
- [Annual rows](../research_artifacts/analyze-app-fixed-v1/annual.csv)
- [Common-cohort stocks](../research_artifacts/analyze-app-fixed-v1/stocks.csv)
- [Trades](../research_artifacts/analyze-app-fixed-v1/trades.csv.gz)

Raw daily prices are not committed.
