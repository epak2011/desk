# Consolidated completed-strategy evidence

This is an audit and consolidation of existing observed outcomes, not a newly
preregistered trading strategy or an untouched holdout experiment.

- Fixed scope: January Top 1/3/5; actual TQQQ/SPXL; academic long-only portfolios
  and momentum variations; five published ETF adaptations. SPY and QQQ in each panel.
- Annual observations only, 2011–2025, 2008–2025, 2001–2025. No artificial
  pre-inception fund histories, incomplete years, deposits or end-date selection
  by each strategy's best performance. Unavailable coverage remains excluded and named.
- Exclude the first January-close 2000 stock year from the cross-study calendar
  panel, and the first January-open 2008 year of the five ETF adaptations. These
  initial observations have different entry boundaries from December-based
  controls. The source-matched original studies stay intact; this is a date
  eligibility correction, not removal of a bad performance year.
- Tie band: 0.01 annual percentage point. Every better/same/worse denominator is
  the complete declared panel. Benchmarks are not counted as winning strategies.
- Annual means, medians, geometric annual returns, worst year, both-benchmark
  wins, overlapping five-year compounded comparisons, 2011–2017 / 2018–2025 era
  diagnostics and removal of each strategy's best year. Report every strategy,
  never promote a newly winning variant. These are descriptive sensitivities.
- January annual returns retain their legacy continuing-account definition.
  No December-close rebase is labelled a fresh January account. Annual return
  indices have no implied fresh-cash ending balance.
- Independently reconcile seven saved annual tapes to original daily paths and
  compute matching daily drawdowns where available. A separately labelled fresh
  first-January-close account is valid for passive ETFs only.
- Pullback cohort tests and stock-by-stock timing tests remain separate; their
  percentages cannot be pooled with portfolio calendar-year counts.
- Actual ETF expenses and financing stay embedded, with no second deduction.
  Zero added commissions/taxes. Historical author portfolios do not establish
  executable retail stock lists, exact paper replications or institutional alpha.
- Untouched data eligibility: no examined archive period is called untouched.
  Independent accounting verification does not remove multiple-testing,
  survivorship, provider-vintage, implementation or historical selection bias.
- No paid APIs, new prices, emails, trades, automatic strategy promotion or live
  rule changes. Source hashes and negative results are retained.

Run `scripts/strategy_scorecard.py`, `scripts/verify_strategy_scorecard.py`, then
`scripts/render_strategy_scorecard.py`. The second requires the existing local
archive root; the first is reproducible from backend checked-in artifacts.
