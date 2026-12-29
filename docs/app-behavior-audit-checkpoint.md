# App behavior audit: first checkpoint

Scope: owner-requested broader audit, tracked in desk #51. Backend base 67614490e9923c1c58fcc14f4dab0767c4ee640f. This is a source/fixture checkpoint, not a completed app audit or verified production deployment. Grok delivered its matrix in #67 and fixes in backend #52–66 and frontend #38–52. It could not comment on #51 because its write credentials were refused. The integrated review now includes those changes.

## Confirmed defect and scoped fix

**P1: contradictory actionable alerts from explicitly untrusted data.** `api_repository._attention_events` considered any freshness except literal `stale` fresh, including `expired`. `attention_engine.build_attention_events` emitted a data-blocked warning but independently continued to emit price invalidation, actionable-entry and near-trigger events. The worker digest and legacy interface also call that shared engine, so its own trust veto is required regardless of caller flags.

Minimal reproduction: a canonical receipt with `action=enter_now`, `data_trust={status: blocked}`, caller `market_fresh=True`, price 90 and invalidation 95. Before the fix the output included both `data_blocked` and `trigger_fired` / `invalidation`. Expired freshness and `executable=False` also passed. Three new engine tests (including seven invalid-trust subcases) and one API test (four trust subcases) establish this behavior independently of snapshots.

Fix: shared `price_data_usable` rejects explicit blocked status, non-executable flag, stale/expired/blocked/unavailable freshness and price-age status. The API uses that same predicate; the engine rechecks it even if a caller says fresh. Degraded-but-executable data with optional context missing retains existing behavior. Data-quality, earnings and position-review messages remain separate from price events. No buy/sell thresholds, execution policies or provider settings change.

Validation: new tests failed before the fix (eight failing subcases/assertions); all 546 backend unittest-discovery tests pass after the fix, including 11 attention tests, 15 API repository tests and three worker-notification tests. `git diff --check` passes. Local unit fixtures do not prove live DB/provider connectivity.

## Intent / actual / evidence / verdict

| Area | Intent | Observed source behavior | Verdict / next proof |
|---|---|---|---|
| Price attention events | Untrusted inputs cannot generate actionable price alerts | Previously explicit trust failures did not veto alerts; fixed in this branch with regression tests | Confirmed defect fixed locally; review/deployment pending |
| Alert source age | Current price alerts need current underlying observations | Grok #56 adds a 96-hour receipt-age cap to the API; worker digest rows still omit `market_fresh`. Legacy `current_attention_events` computes session-aware age. Missing trust keeps legacy permissive behavior | Remaining design/implementation gap; create source-age parity fixtures across all three callers before broadening this fix |
| Analyze actions | Current labels and position management reflect intended rules | Existing source audit #37 and shared-contract/replay PRs remain separate open work | Not reverified here; source/deployed path reconciliation required |
| Hosted frontend parity | Browser uses reviewed current backend behavior | No hosted revision was fetched as part of this checkpoint | Unverified deployment; do not call local fix live |
| Market Outlook | Shared snapshot and economic backdrop, truthful freshness | Existing app freshness and cyclical-backdrop work is in release history | Not retested in this checkpoint; compare actual snapshot IDs and UI output |
| Daily morning email | Same app decision, 09:20 America/New_York, reliable deduplicated delivery | `briefing_scheduler.phase` gates send at 09:20–10:30 ET; morning workflow prepares earlier; `market_briefing.validate_for_delivery` requires a current-ET-day snapshot no older than 30 minutes | Source path inspected only; fixtures/actual workflow receipts needed before passing end-to-end delivery |
| Strategies | Same capital/dates/deposits and correct benchmark accounting | Published prior studies retain named execution conventions; fresh January missing QQQ/cash/holdings remains open | Existing reviewed scopes do not certify all strategies; custom-input and served-artifact parity remain audit tasks |
| Watchlist/privacy | Scoped user state, no cross-user data leakage | No cross-user live access attempted | Requires defensive fixture review of API authorization and state lookup |
| Historical replay fidelity | Replay exactly matches its named rules/execution policy | Existing partial/APP_FIXED studies must preserve limitations | Open #35–43 qualifications retained; no exact-app claim added |

## Reproduction commands

```sh
python -m unittest discover -s tests -p test_attention_engine.py
python -m unittest discover -s tests -p test_api_repository.py
python -m unittest discover -s tests -p test_worker_notifications.py
python -m unittest discover -s tests
```

No paid calls, trades, credentials, email recipients, production jobs or live notifications were changed. This branch intentionally does not claim that absence of trust or timestamps is safe; source-age handling remains explicit follow-up scope for the broader audit.
