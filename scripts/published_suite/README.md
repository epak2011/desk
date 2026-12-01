# Five published-strategy ETF adaptations

Selected for five distinct mechanisms, transparent rules and actual ETF histories, before seeing results. `protocol.json` fixes all rules, departures from the papers, controls and reporting. These are research adaptations, not original-paper or proprietary-fund replications. No performance-based parameter search was performed.

Run from the backend repository root with a research environment containing pandas, numpy and yfinance:

```sh
python scripts/published_suite/fetch_data.py
python scripts/published_suite/run_suite.py
python -m unittest discover -s scripts/published_suite -p 'test_*.py'
python -m unittest tests.test_published_strategy_research
```

The runner freezes a copy of the protocol before calculating results, and refuses changes to it under the same study ID. Outputs under `outputs/published-strategy-suite/` include source hashes, full allocation and cohort ledgers, calendar-year returns and price paths. The runtime serves only compressed, digest-verified saved evidence; it never downloads prices or calls AI. Source downloads can revise, so exact reproduction requires the original hashed inputs.

Common window 2008–2025 includes the financial crisis, COVID and the 2022 stock/bond drawdown. Separate 2008–2017 and 2018–2025 tests restart with equal capital using only historical signal warm-up. The later period is after the cited publications but is not an untouched holdout selected in advance of history. Sector/volatility tests also run from 2000; dual momentum from 2004. Five-asset tests need DBC's post-2006 actual history and warm-up.

Signals know only the last monthly close. Next-session execution retains overnight exposure of the old holdings before rebalancing at open. Subsequent drift is held until the next monthly rebalance. Adjusted open = actual open × adjusted close / actual close; total-return units retain distributions and embedded fund expenses. Portfolio accounting uses holdings plus cash, with no deposits, added costs or taxes. Cash earns zero. No leverage/shorts; the volatility rule is explicitly inverse-variance scaling with an exposure cap, not the paper's unconditional/full-sample volatility rescaling. Equal-risk weights solve the convex positive risk-budgeting objective with fixed covariance shrinkage; solver risk-contribution equality is checked, and failures are not silently replaced by equal weights.

Controls: SPY, QQQ, monthly equal-weight five assets, monthly 50/50 SPY/EFA and monthly equal-weight nine original sector ETFs. Matched asset controls separate allocation mix from the active mechanism; none is a claim of equal realized risk. Percentages describe calendar years or overlapping starting cohorts, never percentages of stocks. Rolling cohorts begin at monthly opens and share an ending close at least 1/3/5 calendar years later. Overlap prevents treating these as independent trials. Daily closing drawdowns omit intraday lows. Current expense ratios are not subtracted again from actual ETF returns.

Sources and qualifications are embedded in the protocol and displayed in both Streamlit and Lovable. Full common-period CAGR: diversified trend 4.02%, dual momentum 7.53%, sector momentum 8.19%, capped volatility-managed equity 6.54%, unlevered ERC 3.97%; SPY 10.96%, QQQ 15.75%. Some adaptations reduced drawdowns dramatically, but none earned a return-enhancement recommendation in this sample. These findings do not disprove the original literature.
