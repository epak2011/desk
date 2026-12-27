# Analyze historical validation v1 — fixed execution brief

Prepared for joint Codex/Grok work, December 27, 2026. Research only. No model calls, new paid data, production activation or changes to thresholds. This freezes the next study, not an untouched historical holdout: much of this history has already been inspected.

## Question and order

For a stock selected independently on fundamentals, do the current hosted-source technical labels improve entry timing or position management compared with holding that same stock? A broad-universe test estimates frequency of usefulness; it does not assume the investor buys the whole index. A present-day watchlist is a separate retrospective subset, not a point-in-time stock-selection strategy.

1. Establish source replay fidelity and accounting correctness.
2. Run entry-only timing against immediate purchase.
3. Run the previously documented full-management convention, separately and with its sizing effects visible.
4. Attribute gaps before proposing any new rule. Do not begin a classifier or parameter search in this study.

## Source and data freeze

- Use `analyze_decision_adapter.compute_state` / `replay_completed_close` from PR #39, including correction 43f62f2. Record actual commit and hashes of adapter, Analyze contract, tactical engine, decision contract, position policy, replay and accounting code. Do not silently use a fast replacement for level detection.
- Reference behavior retains positional relative strength and MA200 fallback before 200 bars. A date-aligned RS repair is NOT part of this run.
- Define historical input windows as the preceding two calendar years through each completed decision session. This is an explicit approximation of the worker's Yahoo `period=2y` request, not exact past retrieval provenance. Check the effect against the earlier full-history-prefix replay on fixed checkpoints before combining reports.
- Decision at completed exchange close; execution no earlier than next session's observed open. Use the exchange calendar, including early closes. Price adjustment, split/dividend accounting and execution share units must reconcile independently. No same-close fill using a signal first learned at that close.
- Reuse archived free provider files. Freeze file digests, coverage, exclusions, identities and source vintages before aggregate results. Validate OHLC, split events, dividends, duplicate dates and required benchmark observations. Missing executable prices remain explicit unscored/blocked cases, not silently filled or discarded.
- Primary sample: archived S&P 500-proxy cohort, completed 2021–2025. Report exact actual count after validation, all omissions and reasons. Current-survivor sampling is NOT historical membership. Earlier available eras are labeled sensitivity analysis. Keep partial 2026 separate.
- No dated historical receipts are required to simulate today's source. Their absence limits the claim to current-source reconstruction, not literal historical app recommendations or personal trades.

## Fidelity gate before return claims

Run original unaccelerated compute+overlay versus the shared adapter on fixed real-data checkpoints and synthetic Enter/Watch/Hold Off/Avoid/extension cases. Require matching action, levels, stops, size and invariant issues after documented numeric normalization. Test future-data perturbation, cutoff boundaries, input ordering, missing bars, and source-window boundaries. Historical receipt provenance must remain `historical_reconstruction`, never live trusted execution. Record mismatch counts, not only examples that match.

## A. Entry usefulness — primary decision experiment

- Each account has a $10,000 single-stock sleeve, no deposits, no leverage. Immediate control buys the same stock at the first eligible open after the origin decision close.
- Rules account waits for the first current-source Enter/Enter Now/Accumulate label, then buys at the next observed open. Both invest the same sleeve amount once and subsequently hold to the SAME origin-relative endpoint. This deliberately isolates timing; it does not claim to reproduce discretionary starter sizing or the full app.
- Use all first-trading-session monthly origins with mature 63- and 252-session endpoints in 2021–2025. Fix the origin convention to the preceding completed session's information. Hold/Watch/Hold Off/Avoid while flat means wait; no imposed buy deadline. A never-buy account remains cash through the endpoint and stays in the denominator.
- Cash yield zero, commissions/slippage/taxes zero for both. Actual ETF expenses are irrelevant to individual-stock tests. Dividends and splits follow the explicitly validated stock accounting, not a guessed extra return.
- Waiting duration, entry price, never-buy fraction, distributions and missed holding returns are required outputs. A later buy must not move the endpoint and create a different holding horizon.

## B. Full management — distinct named-convention replay

Reuse the archived APP_FIXED policy only after matching its documented assumptions against the actual code. It included a one-third trim once per position and break-even stop raises as interpretations, NOT uniquely specified app orders. Record the actual size/risk/cap defaults and deterministic actions in a frozen machine-readable policy BEFORE running. If that policy cannot be reproduced from supplied evidence, report that exact gap and implement the defined entry experiment first; do not fabricate personal behavior.

Use the same-stock, same-allowed-budget holding control. Keep whole-account cash and stock-sleeve units visible. Decompose initial wait/size and subsequent management using an entry-matched hold control; do not call partially invested versus fully invested performance a pure timing effect. Include helpful exits, harmful exits, trims, stops, reentries and never-reentered paths. Existing full-exit rules are saved-stop breach or structural Avoid below both MA50/MA200; no new sell burden is introduced here.

## Reporting contract

- Primary: percentage of STOCKS better/same/worse, not percentage of overlapping trades. Within each stock and origin-year, equally average paired origin return gaps for each horizon, then classify the stock; also show each year's counts. Disclose other aggregations separately.
- Same tolerance: +/-0.01 percentage points, matching the prior comparison convention. Also report fractions exceeding +/-1 percentage point as material-gap context, not a newly selected winner rule.
- Every row gives numerator, denominator, better/same/worse counts and percentages summing to 100, mean/median gap, percentile tails, waiting cash and coverage. Distinguish percentage points from relative percentages, cumulative from annual returns, and account from stock-budget results.
- Full-management continuous results and fresh annual-reset results are separate; do not annualize partial years. Report daily drawdown and annual gains/gaps. SPY and QQQ are supplementary matched-date context; same-stock holding is the main timing control.
- Exports: frozen protocol/policy/input manifest; per-stock/per-origin summaries; annual tables; action-to-fill ledger; cash/share reconciliation; QA report; compact dashboard/report. Do not upload raw licensed prices or personal data to public GitHub.

## Acceptance and stopping criteria

Financial claims wait until parity, causality and cash/holdings/terminal-wealth checks pass. Report all results including failure. More than half of stocks outperforming with positive median gap across reasonably distinct eras would be encouraging descriptive evidence; it is NOT a sufficient significance test or automatic deployment criterion. Dependence, multiple testing and previously inspected data remain explicit. A few exceptional winners or reduced drawdown alone do not establish better entry returns.

If this correctly specified reference still underperforms broadly, state that plainly. Investigate event-level causes before a small, separately frozen change. Do not search new thresholds until some variant wins. Any ex-ante stock-type eligibility rule requires labels available before the decision and historical transfer checks; hindsight winners are hypothesis generators only.

## Joint execution

Codex supplies/reviews parity and accounting checks; Grok should implement the historical runner and execute the fixed primary study using the existing archived cohort. Link an implementation/results PR to #39, post exact missing inputs rather than asking the owner to relay routine choices, and preserve old artifacts. This brief does not authorize merging or publishing production changes.
