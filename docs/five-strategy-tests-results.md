# Five documented strategy tests

These are the five published ETF adaptations already frozen in `scripts/published_suite/protocol.json`. They were chosen because the desk documents them as distinct mechanisms, and because January winners, Analyze entry-only waits, and APP_FIXED management were already tested separately. No threshold was changed after returns were computed.

This run uses a new Yahoo vintage downloaded at 2026-12-28T23:15:17Z. The earlier Analyze stock download does not contain the required ETFs and its SPY history starts in December 2018. The new vintage is not an exact replication label for `published-suite-v1`, although the completed-window terminal values match that earlier saved suite closely. The earlier artifact was left unchanged.

Each account starts with $10,000. There are no deposits. Cash yield, commissions, and taxes are zero. ETF expenses stay inside the adjusted prices. A signal uses the prior month-end close and trades at the next month's first open. The primary window is 2008-01-02 through 2025-12-31. The retained daily source ends on 2025-12-31. This run is not current through 2026. Partial 2026 is omitted because those sessions are not in the retained source, and a new download would be a different vintage. The 2008–2017 and 2018–2025 windows restart with fresh capital and are reported separately.

Three comparisons are kept separate, all with the same $10,000, dates, and next-open fills:

- Matched hold: each strategy against its protocol hold control.
- SPY: each strategy against SPY buy and hold.
- QQQ: each strategy against QQQ buy and hold.

Calendar-year return gaps classify each year. Same means within ±0.01 percentage points. Counts below are years, not stocks. Drawdown is the daily closing-mark decline from the running peak, with the $10,000 start included in that peak. Intraday lows are omitted.

## Primary completed window, 2008–2025

| Strategy | Hold control | Better | Same | Worse | Mean gap vs hold | Median gap vs hold | Strategy terminal | Hold terminal | SPY terminal |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Diversified trend following | Equal-weight five assets | 5 | 0 | 13 | −1.95 pp | −2.48 pp | $20,327 | $25,899 | $64,992 |
| Dual momentum allocation | 50% SPY / 50% EFA | 7 | 0 | 11 | −1.11 pp | −5.01 pp | $36,927 | $37,496 | $64,992 |
| Sector momentum rotation | Equal-weight nine sectors | 8 | 0 | 10 | −1.95 pp | −3.82 pp | $41,201 | $54,975 | $64,992 |
| Volatility-managed equity | SPY buy and hold | 3 | 0 | 15 | −5.77 pp | −7.01 pp | $31,244 | $64,992 | $64,992 |
| Equal risk contribution | Equal-weight five assets | 5 | 0 | 13 | −2.00 pp | −3.38 pp | $20,164 | $25,899 | $64,992 |

Each row has 18 scored years. Better, same, and worse sum to 18. All five strategies lagged their matched hold on the median annual gap and on terminal wealth. Smaller drawdowns are context only. They are not the classification.

Versus SPY buy and hold over the same 18 years:

| Strategy | Better | Same | Worse | Mean gap | Median gap |
| --- | ---: | ---: | ---: | ---: | ---: |
| Diversified trend following | 3 | 0 | 15 | −8.41 pp | −10.41 pp |
| Dual momentum allocation | 2 | 3 | 13 | −4.48 pp | −4.02 pp |
| Sector momentum rotation | 7 | 0 | 11 | −3.34 pp | −6.10 pp |
| Volatility-managed equity | 3 | 0 | 15 | −5.77 pp | −7.01 pp |
| Equal risk contribution | 4 | 0 | 14 | −8.46 pp | −9.97 pp |

Dual momentum matched SPY within the 0.01 point tolerance in 2014, 2021, and 2024.

Versus QQQ buy and hold over the same 18 years. QQQ terminal wealth is $139,135. QQQ daily closing-mark drawdown is −50.04%. SPY daily closing-mark drawdown is −52.40%.

| Strategy | Better | Same | Worse | Mean gap | Median gap | Strategy terminal | Strategy drawdown |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Diversified trend following | 2 | 0 | 16 | −14.83 pp | −14.89 pp | $20,327 | −14.78% |
| Dual momentum allocation | 3 | 0 | 15 | −10.90 pp | −8.04 pp | $36,927 | −33.72% |
| Sector momentum rotation | 5 | 0 | 13 | −9.76 pp | −11.08 pp | $41,201 | −49.90% |
| Volatility-managed equity | 4 | 0 | 14 | −12.19 pp | −11.31 pp | $31,244 | −12.46% |
| Equal risk contribution | 3 | 0 | 15 | −14.88 pp | −14.84 pp | $20,164 | −17.65% |

Each QQQ row has 18 scored years. Better, same, and worse sum to 18. All five strategies lagged QQQ on the median annual gap and on terminal wealth.

## Separate completed windows

These windows restart at $10,000. They are not slices of the continuing 2008 account.

| Window | Strategy | Better | Same | Worse | Mean gap vs hold | Median gap vs hold |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 2008–2017 | Diversified trend | 3 | 0 | 7 | −1.29 pp | −2.54 pp |
| 2008–2017 | Dual momentum | 4 | 0 | 6 | −0.24 pp | −5.01 pp |
| 2008–2017 | Sector momentum | 4 | 0 | 6 | −2.98 pp | −3.82 pp |
| 2008–2017 | Volatility-managed equity | 1 | 0 | 9 | −3.46 pp | −5.00 pp |
| 2008–2017 | Equal risk contribution | 4 | 0 | 6 | −0.36 pp | −2.95 pp |
| 2018–2025 | Diversified trend | 2 | 0 | 6 | −2.79 pp | −1.99 pp |
| 2018–2025 | Dual momentum | 3 | 0 | 5 | −2.19 pp | −3.77 pp |
| 2018–2025 | Sector momentum | 4 | 0 | 4 | −0.67 pp | −2.31 pp |
| 2018–2025 | Volatility-managed equity | 2 | 0 | 6 | −8.66 pp | −10.96 pp |
| 2018–2025 | Equal risk contribution | 1 | 0 | 7 | −4.05 pp | −3.57 pp |

In 2008–2017, dual momentum and equal risk contribution finished above their matched holds even though more years were worse than better. Year counts and terminal wealth are both reported.

## Coverage and checks

Coverage is 2008-01-02 through 2025-12-31. All 16 required tickers in the retained daily source end on 2025-12-31. No strategy was blocked. No 2026 session is scored.

- Independent cash-and-share ledgers matched every strategy, matched hold, SPY, and QQQ terminal. Maximum difference $6.6e-10. Audit file: `research_artifacts/five-strategy-tests-v1/ledger-audit.json`.
- Changing prices after 2019-12-31 did not change any strategy's allocation on that date.
- The archived 2008–2025 hold and SPY counts are unchanged. Archive: `research_artifacts/five-strategy-tests-v1/archived-2008-2025/`.
- `research_artifacts/published-suite-v1.json.gz` still matches the hash recorded before this run.
- Executable tests: `python3 -m pytest tests/test_five_strategy_tests.py -q`.

## Earlier results kept separate

The earlier saved published suite reported common-window CAGRs of 4.02%, 7.53%, 8.19%, 6.54%, and 3.97%, against SPY 10.96% and QQQ 15.75%. Those figures remain the prior result. This study adds the calendar-year better/same/worse counts and the matched-hold gaps on the new vintage.

## Files

- [Protocol](../research/five-strategy-tests-v1/protocol.json)
- [Summary counts](../research_artifacts/five-strategy-tests-v1/summary.json)
- [Summary table](../research_artifacts/five-strategy-tests-v1/summary.csv)
- [Annual gaps](../research_artifacts/five-strategy-tests-v1/annual-gaps.csv)
- [Download manifest](../research_artifacts/five-strategy-tests-v1/download-manifest.json)
- [Independent ledger audit](../research_artifacts/five-strategy-tests-v1/ledger-audit.json)
- [Archived 2008–2025 run](../research_artifacts/five-strategy-tests-v1/archived-2008-2025/summary.json)
- [Executable tests](../tests/test_five_strategy_tests.py)

Raw daily prices are not committed.
