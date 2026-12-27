## What this test is, and what it is not

Current deployed hosted-app source applied to historical daily data, with the user's stated instruction-following behavior represented by the explicitly frozen paper convention. This is not literal historical app receipts or the user's actual trades/settings. Discretionary trim amounts/new stops are not uniquely specified in the app; the test uses one-third trims once per position and break-even protection. No production changes.

The app actually begins computing at50observations, not the earlier research's roughly200. The expanded source tape preserves MA200fallback-to-current-price before200bars instead of fabricating a long average. Source code and live website/backend receipt route were verified. Complete original-source/Pandas checkpoints are checked against acceleration. Deployed relative-strength behavior is preserved, rather than silently using the date-aligned research repair.

## Main2021–2026 common-start result

| mode | stocks | mean_return_pct | mean_gap_account_pp | median_gap_account_pp | better_pct | same_pct | worse_pct | mean_drawdown_pct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| APP_FIXED | 485.00 | 27.67 | -18.34 | -11.10 | 24.74 | 0.00 | 75.26 | -6.40 |
| ENTRY_HOLD | 485.00 | 26.40 | -19.61 | -10.12 | 23.09 | 0.00 | 76.91 | -4.31 |
| HOLD_ALLOWED | 485.00 | 46.01 | 0.00 | 0.00 | 0.00 | 100.00 | 0.00 | -15.46 |
| UNAMBIGUOUS_CONTROL | 485.00 | 31.21 | -14.80 | -10.17 | 24.12 | 0.00 | 75.88 | -9.09 |

Benchmark invests the SAME allowed25%stock budget at the first open, with75%cash. Account gaps are percentage points of the$100,000account. Multiply by4for percentage points relative to the original$25,000stock budget; that is not a different strategy or an annualized return. Source sizing uses account/risk/cap defaults, not guessed actual personal settings. Full-available histories with later starts are separately attached.

## Annual fresh-account checks — primary app convention

| cash_model | year | stocks | mean_gap_account_pp | median_gap_account_pp | mean_gap_stock_budget_pp | better_pct | same_pct | worse_pct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| lagged_yield | 2021 | 485 | -5.10 | -4.33 | -20.42 | 11.55 | 0.00 | 88.45 |
| lagged_yield | 2022 | 491 | 1.87 | 1.67 | 7.50 | 61.51 | 0.00 | 38.49 |
| lagged_yield | 2023 | 492 | -3.74 | -2.28 | -14.94 | 30.89 | 0.00 | 69.11 |
| lagged_yield | 2024 | 494 | -2.73 | -2.23 | -10.91 | 31.17 | 0.00 | 68.83 |
| lagged_yield | 2025 | 497 | -2.31 | -1.52 | -9.24 | 35.21 | 0.00 | 64.79 |

These are252-session resets. Continuous calendar marks of the original full book are separate. The partial2026tail is not a complete calendar-year result.

## Individual winners and repeatability

| ticker | start | gap_stock_budget_pp | initial_wait_and_size_effect_account_pp | post_first_buy_management_effect_account_pp | discretionary_convention_effect_account_pp | never_bought | annual_cases | positive_annual_cases | mean_annual_gap_account_pp |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| APP | 2021-06-25 | 964.13 | -59.51 | 300.55 | -12.08 | False | 4.00 | 1.00 | -43.80 |
| MRNA | 2021-01-04 | 547.14 | -24.22 | 161.00 | -12.00 | False | 5.00 | 4.00 | 1.95 |
| HOOD | 2021-10-08 | 305.69 | 14.35 | 62.08 | -44.76 | False | 4.00 | 1.00 | -8.62 |
| CVNA | 2021-01-04 | 279.82 | -5.15 | 75.10 | -38.39 | False | 5.00 | 2.00 | -43.71 |
| NFLX | 2021-01-04 | 136.28 | 0.04 | 34.03 | -12.20 | False | 5.00 | 2.00 | -0.84 |
| PLTR | 2021-01-04 | 134.02 | -120.64 | 154.14 | -84.06 | False | 5.00 | 1.00 | -21.05 |
| COIN | 2021-06-24 | 130.10 | 10.66 | 21.87 | 16.52 | False | 4.00 | 2.00 | -13.37 |
| TER | 2021-01-04 | 117.10 | -10.59 | 39.87 | 49.94 | False | 5.00 | 2.00 | -0.54 |
| FISV | 2021-01-04 | 100.45 | 12.17 | 12.94 | -4.26 | False | 5.00 | 3.00 | 1.30 |
| INTC | 2021-01-04 | 88.61 | 0.36 | 21.79 | -10.70 | False | 5.00 | 2.00 | -1.13 |
| FIS | 2021-01-04 | 84.08 | 17.18 | 3.84 | -1.44 | False | 5.00 | 4.00 | 2.61 |
| CHTR | 2021-01-04 | 81.61 | 19.05 | 1.35 | 2.11 | False | 5.00 | 4.00 | 3.78 |
| BE | 2021-01-04 | 79.74 | -102.12 | 122.06 | 24.86 | False | 5.00 | 2.00 | -2.11 |
| ILMN | 2021-01-04 | 76.02 | 11.78 | 7.23 | -10.11 | False | 5.00 | 5.00 | 5.17 |
| APTV | 2021-01-04 | 73.36 | 16.76 | 1.58 | -0.65 | False | 5.00 | 3.00 | 1.54 |

All winners AND losers are retained. Later-start or short-history wins are not directly comparable with a common2021start. A full-path winner does not establish that the stock is permanently suited to the rules. First-entry effect includes the initial sizing difference; post-first-buy management includes adds, partial profits, exits and reentry. Those two effects reconcile to the full account gap. The discretionary-convention contrast is a separate control, not another additive component.

## Could an initial app context identify usefulness beforehand?

| cash_model | family | cases | app_selections | mean_gap_account_pp | median_gap_account_pp | positive_cases | selection_pct |
| --- | --- | --- | --- | --- | --- | --- | --- |
| lagged_yield | benchmark_regime | 1483 | 0 | 0.00 | 0.00 | 0 | 0.00 |
| lagged_yield | entry_action | 1483 | 0 | 0.00 | 0.00 | 0 | 0.00 |
| lagged_yield | structural_state | 1483 | 0 | 0.00 | 0.00 | 0 | 0.00 |
| lagged_yield | trend_leadership | 1483 | 0 | 0.00 | 0.00 | 0 | 0.00 |

Exploratory only: completed2021annual outcomes select fixed cells using other issuer folds, positive mean AND median and>=50issuers;2023–2025test inception contexts are known BEFORE each account starts.2022is not sneaked into the training labels across the cutoff. Four fixed context families are all reported; none substitutes for the primary app replay. All history was previously inspected and survivor bias remains. Zero qualified/selected cells is not proof of an adaptive edge by matching holding.

## Entry-call quality is a different question

Every actual app action is also scored at21/63/252sessions from next open, using exact split-normalized prices and cash dividends. Comparisons are against the same stock/year's ALL mature-date base rate, not a naive positive-return percentage. These directional outcomes do not include discretionary position management or prove a buy-now signal is a complete strategy. All dates, missed horizons, unfavorable actions and cases remain visible.

## Limits

Recent S&P500proxy membership, omitted delisted history, revised provider prices, and simplified corporate actions constrain inference. HOLXmissing data, HUBBcorrupt OHLC and VYLR26bars remain excluded. FDXF/HONAare included when actual50-bar eligibility is met. No personal historical holdings/edits, original input vintages, or intraday app refresh decisions are fabricated. Next-open/gap-contingent execution is hypothetical. All fees/slippage/taxes are zero. Numeric execution conventions and source eligibility/API-normalization fixes are versioned openly; earlier research artifacts are preserved.
