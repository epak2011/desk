# Missing-history state (A4)

## Defect

With 50 to 199 daily bars, `tactical.compute` sets `ma200` to the current price. `data_trust.assess_decision_data` would block a missing `ma200`, so the substitute made unavailable history look valid. With 200 to 249 bars the engine's 200-day slope helper returns 0, because the slope needs 250 bars.

## Behavior

`missing_history.compute` (`missing-history-v2`) wraps `date_aligned_rs.compute` in both worker refresh paths and every Streamlit call site. Live decisions use engine version `rules-2026.12-b`.

| Daily bars | Decision | `history` |
| --- | --- | --- |
| 1 to 199 | `action = "insufficient_history"`, shown as "Not enough price history" | `status = "insufficient"`, `missing = ["ma200"]` |
| 200 to 249 | Unchanged engine output | `status = "complete"`, `ma200_slope_status = "unavailable"`, `ma200_slope = null` |
| 250 or more | Unchanged engine output | `status = "complete"`, `ma200_slope_status = "available"` |

Below 200 bars the state keeps price, daily change, the date span and closing range of the available history, and each indicator that has enough bars. `ma200`, setup score, entry and exit levels, targets, sizing and reward/risk are null. The receipt has `data_trust.status = "blocked"` and `executable = false`.

The date checks from `date_aligned_rs` apply here too. Duplicate, unsorted or malformed price dates produce no state at any length. Below 200 bars, a benchmark that is invalid or more than one NYSE session behind only removes relative strength and the market regime. Receipts keep the `source_bar` provenance from #72.

The 250-bar figure only describes whether the slope can be measured. It adds no trading threshold.

## Contract

`history` is published on `decision`, `analyze_page` and each watchlist item. It carries `version`, `status`, `label`, `available_bars`, `required_bars`, `missing`, `ma200_slope_status`, `ma200_slope`, `ma200_slope_required_bars`, `message`, `first_bar`, `last_bar`, `range_high` and `range_low`. Rows saved before this version have no `history` and are served as before until their next market refresh.

`contracts/openapi.yaml` lists `insufficient_history` as a decision action and describes `history`. The methodology actions explain the state.

## Enforcement

- The worker reapplies the guard after the execution overlay. It records no shadow evaluations, entry events or calibration log entries for these tickers.
- The API reapplies the guard when reading saved rows, so a row whose history is insufficient cannot be served as Enter.
- `position_assessment` returns `status = "insufficient_history"` with no assessment. Portfolio sizing stays at 0%.
- Alerts drop price, action-change and data-blocked events for these tickers. Earnings reminders remain.
- Streamlit finalizers return the guarded state, and cached or logged actions cannot replace it. Streamlit's own history loader still requires 50 bars.

## Company context and research

Company facts do not depend on price history. For short histories the API keeps `security_profile` and adds `analyze_page.company_context`, built only from provider metadata. The refreshed market profile takes precedence over metadata saved with an older report.

- Overview: the provider's `long_business_summary`. Generated text is never used in its place.
- Fundamentals: revenue and earnings growth, gross, operating and profit margins, trailing and forward P/E, PEG, EV/EBITDA and debt/equity, when supplied.
- The confirmed next earnings date, estimated EPS and verified third-party analyst consensus stay in `portfolio_manager`.

Generated research (thesis, drivers, risks, valuation commentary, timing, deep dive, quality tier, decision memo, technical and PM narrative, and the AI assessment) mixes company analysis with technical trade calls and cannot be separated reliably, so it stays hidden. `company_context.research_limit` explains this. No paid research is generated for these tickers.

`tactical.py` and the frozen research files are unchanged.

## Release order

Release the companion frontend change (https://github.com/epak2011/tradingdeskinvestments/pull/54) first. It accepts responses with or without `history`. Then release this backend change after #70 and #72, which it builds on.

## Shared hosted computation and explicit refresh

`live_rules.compute` is the worker's single deterministic pipeline: the history
and date-alignment guard, the existing execution overlay, and the history guard
again. `current_rules_replay.compute` calls the same pipeline on each decision's
two-calendar-year window. Its separate replay identity and frozen sources keep
new results separate from the archived positional-RS studies. This establishes
technical-call parity, not historical AI, provider availability, discretionary
execution, or investment outperformance.

A source-stale receipt is never made executable by a retry. An explicit Refresh
queues only a new `market_snapshot` collection even if the blocked receipt was
captured recently. Incomplete history alone does not create a retry loop.
