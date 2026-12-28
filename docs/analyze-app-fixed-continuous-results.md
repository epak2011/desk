# Continuous APP_FIXED results, 2021–2025

This is `analyze-app-fixed-continuous-v1`, a separately labeled continuous account from the 2021-01-04 open through the 2025-12-31 close. The claim is a current-adapter reconstruction of the named APP_FIXED convention. Frozen annual outputs in `research_artifacts/analyze-app-fixed-v1/` are unchanged. Several of those annual windows are 252 sessions and extend into early January, so they keep their exact endpoint dates.

On the continuous common cohort, **86 of 483 stocks (17.8%)** finished above the same-stock 25% holding control, 1 were the same, and **396 (82.0%)** finished below it. The median account gap was **-11.61 percentage points**. The mean account gap was **-17.89 percentage points**.

The account runs from the 2021-01-04 open through the 2025-12-31 close. The seed decision uses the 2020-12-31 close. Cash yield and external costs are zero. Thresholds, sizing defaults, the one-third trim, and the saved-stop convention are the same as `analyze-app-fixed-current-v1`.

## Controls

- Holding control: buy $25,000 of the same stock at the 2021-01-04 open and hold $75,000 cash.
- Entry-matched hold: stay in $100,000 cash until APP_FIXED's first buy. At that open, clone the post-fill cash and shares, including the first-fill size. Never trade afterward. Splits and dividends still apply.
- Never-entry: if APP_FIXED never buys, the entry-matched account stays at $100,000 cash and the stock stays in the denominator.

## Decomposition

Dollar identity, checked on every scored stock:

`APP_FIXED terminal − holding-control terminal = (entry-matched terminal − holding-control terminal) + (APP_FIXED terminal − entry-matched terminal)`

The first difference is the combined effect of waiting and the first-buy size. The second difference is subsequent management after that clone: later adds, trims, exits, and reentries. This is an accounting identity for the named convention. The split describes this convention's path. It does not establish that waiting, sizing, or later management independently caused the gap. The wait-and-size component combines delayed entry and the first-buy size, including time spent partly in cash.

| Component | Mean dollars | Median dollars | Mean account pp | Median account pp | Mean stock-budget pp | Median stock-budget pp |
| --- | --- | --- | --- | --- | --- | --- |
| Initial wait and size | -18846.03 | -11459.54 | -18.85 | -11.46 | -75.38 | -45.84 |
| Subsequent management | 951.26 | -613.28 | 0.95 | -0.61 | 3.81 | -2.45 |
| Full APP_FIXED gap | -17894.76 | -11610.41 | -17.89 | -11.61 | -71.58 | -46.44 |

Mean dollars reconcile. The mean reconciliation error is -3.638e-12 dollars. Medians are shown separately and are not added.

Account percentage points use $100,000. Stock-budget percentage points use the original $25,000 budget. Same means within ±0.01 account percentage points. 72 stocks had an account gap above +1 point and 381 had a gap below −1 point.

Among stocks that entered, the median first-buy notional was $6250.00. Entered stocks: 483. Never-entry stocks: 0.

## Never-entry cases

0 common-cohort stocks never received an APP_FIXED buy. Their entry-matched accounts remain cash.

| Ticker | APP_FIXED terminal | Entry-matched terminal | Hold terminal | Account gap (pp) |
| --- | --- | --- | --- | --- |
| none | | | | |

## Continuous marks

These are mark-to-mark gains of the uninterrupted account, measured at each year's last session. They are not annual-reset returns.

| Year | Mark session | Mean APP_FIXED gain (%) | Mean entry-matched gain (%) | Mean hold gain (%) | Mean account gap vs hold (pp) |
| --- | --- | --- | --- | --- | --- |
| 2021 | 2021-12-31 | 2.50 | 1.74 | 7.61 | -5.11 |
| 2022 | 2022-12-30 | -1.28 | -0.74 | -2.70 | -3.55 |
| 2023 | 2023-12-29 | 1.29 | 1.36 | 5.38 | -7.86 |
| 2024 | 2024-12-31 | 2.33 | 1.68 | 6.13 | -12.68 |
| 2025 | 2025-12-31 | 1.58 | 1.51 | 5.32 | -17.89 |

Mean APP_FIXED account return over the full continuous period: 6.74%. Mean holding-control return: 24.63%. Mean entry-matched return: 5.79%. Mean APP_FIXED daily drawdown: -7.57%. Mean holding-control drawdown: -15.77%.

## Management activity

| Stocks | Entries | Adds | Trims | Exits | Reentries | Never reentered | Helpful exits | Harmful exits | Same exits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 483 | 7046 | 13755 | 3935 | 6759 | 6563 | 196 | 1829 | 4921 | 9 |

An exit is labeled helpful or harmful by comparing the sale proceeds with holding those sold shares until the next reentry open, or until the 2025-12-31 close if the account never reentered. That label is conditional on the dates this policy chose.

## Coverage

The common cohort requires a computable seed state on 2020-12-31 and complete prices and states through 2025-12-31. Later listings and missing sessions stay out of the headline denominator and are listed below. Unavailable source files are not replaced.

| Reason | Stocks |
| --- | --- |
| $AES: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 | 1 |
| $FDXF: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 | 1 |
| $HOLX: possibly delisted; no timezone found | 1 |
| $HONA: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 | 1 |
| $TECH: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 | 1 |
| $VYLR: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 | 1 |
| Inconsistent OHLC range. | 1 |
| missing_seed_state | 14 |

| Ticker | Reason |
| --- | --- |
| ABNB | missing_seed_state |
| AES | $AES: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 |
| APP | missing_seed_state |
| CEG | missing_seed_state |
| COIN | missing_seed_state |
| DASH | missing_seed_state |
| EXE | missing_seed_state |
| FDXF | $FDXF: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 |
| GEHC | missing_seed_state |
| GEV | missing_seed_state |
| HOLX | $HOLX: possibly delisted; no timezone found |
| HONA | $HONA: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 |
| HOOD | missing_seed_state |
| HUBB | Inconsistent OHLC range. |
| Q | missing_seed_state |
| RDDT | missing_seed_state |
| SNDK | missing_seed_state |
| SOLV | missing_seed_state |
| TECH | $TECH: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 |
| VLTO | missing_seed_state |
| VYLR | $VYLR: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 |

## Benchmark context

Same-stock holding remains the control. SPY and QQQ are supplementary matched-date context only.

- SPY: matched-date fully invested buy-and-hold account return 90.49% from 2021-01-04 open to 2025-12-31 close.
- QQQ: matched-date fully invested buy-and-hold account return 98.76% from 2021-01-04 open to 2025-12-31 close.

## Verification

- Transition fixtures cover the decomposition identity, first-buy clone, never-entry cash, clone-day split and dividend, and helpful versus harmful exit labels.
- Independent wallets rebuilt every scored APP_FIXED path. Maximum difference $0.0.
- Entry-matched wallets rebuilt from the cloned first-buy cash and shares. Maximum difference $0.0.
- 617138 completed-close states were computed with the current adapter from the frozen price vintage.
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
