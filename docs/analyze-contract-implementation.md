# Analyze decision contract implementation

This change implements the additive contract requested in [PR 38](https://github.com/epak2011/desk/pull/38#issuecomment-8128455250). It follows the source audit in [PR 37](https://github.com/epak2011/desk/pull/37). It has not been published to production.

## Shared decision adapter

`analyze_decision_adapter.py` defines the shared computation and receipt path named `analyze-positional-rs-v1`. Both `worker.refresh_market_snapshot` and `worker._fresh_tactical_state` use it. It calls the existing `tactical.compute`, then `tactical.apply_extension_execution_overlay`, then `decision_contract.build_decision_receipt`.

Relative strength remains positional. The worker still uses the latest downloaded daily bar, including an unfinished intraday bar. `tactical.py` and `decision_contract.py` are unchanged, preserving their frozen experiment hashes. `worker.py` already differed from the active entry-event registration before this change.

`analyze_decision_adapter.replay_completed_close(ticker, history, benchmark, as_of=...)` runs the same adapter for research. Its cutoff must include a timezone. It retains only bars whose scheduled session had closed by that cutoff, in their original order. The result is marked `historical_reconstruction`, is not saved, and is not treated as a verified live decision. Its `captured_at` is the time of reconstruction; `provenance.research_cutoff` records the requested cutoff.

Existing historical backtests and their saved results remain unchanged. They can continue to serve as historical references. The new completed-close function is the separate research entry point for this contract. A reconstruction cannot establish what the hosted service actually issued, recover an intraday snapshot from final daily bars, or establish user trades, fills, or cash.

## Trust and compatibility

New worker receipts contain `analyze_contract`, including the existing `data_trust.assess_decision_data` assessment and a three-state result:

| Status | Meaning |
|---|---|
| `trusted` | The existing assessment is trusted, and both the ticker and SPY have known, current source sessions. |
| `blocked` | The existing assessment is blocked, or a source session is stale. |
| `unknown` | Trust is missing, degraded, unrecognized, or cannot be verified. Historical reconstructions are also unknown for live execution. |

The public decision response and `analyze_page` expose an allowlisted `analyze_contract`. Reading an old receipt derives this view without rewriting the saved receipt. A newly recorded trusted receipt is checked again for session freshness when read.

The existing top-level `executable` boolean and receipt `data_trust` retain their previous behavior. In particular, a legacy receipt with no trust still returns top-level `executable: true`. Clients must use `analyze_contract.trust.verified_executable`, which is `true`, `false`, or `null`, to determine verified status.

This compatibility choice follows from tracing consumers:

- `public_contract.decision_payload` defaults missing legacy trust to executable.
- `api_repository.position_assessment`, watchlist construction, and `attention_engine` read the existing receipt trust. Writing the new assessment into that old field would also change private position assessments and alerts.
- The deployed frontend treats `executable: false` as blocked and replaces the recommendation headline with "Sit this one out for now."
- The frontend normalizer previously copied the top-level executable value into missing trust. Its data-quality control is currently hidden.
- The Lovable proxy relays the API response verbatim.

For existing frontends, the backend appends trust and unfinished-bar notices to `analyze_page.why_action.items`, which that frontend already displays. The companion frontend change displays these notices beside the recommendation and labels unverified recommendations as informational. Watchlist and attention endpoints retain their existing trust fields; this change does not migrate those surfaces.

## Source provenance

Each new receipt records, for the ticker and SPY:

- The provider's daily-bar index timestamp and session date. A daily index timestamp labels a bar; it is not the time of the last trade.
- Download start and completion times.
- Scheduled session open and close.
- `completed`, `unfinished`, or `unknown` bar state.
- Source freshness and the number of bars.

U.S. sessions use the XNYS calendar, including holidays and early closes. Crypto uses UTC daily bars. Symbols with foreign-listing suffixes or futures notation are recorded as unknown. If a download starts before the close and ends after it, the bar is conservatively recorded as unfinished. Batch callers pass the original benchmark download time. If a caller supplies a benchmark without that time, the time remains null.

Daily-session freshness considers a bar current when it belongs to the latest completed session or the current session. It does not measure intraday quote latency. A bar recorded as unfinished remains unfinished in that receipt even after the session later closes.

An unfinished-bar receipt becomes informational/unknown once that session closes, until a post-close refresh supplies a completed bar. It does not become a verified completed-session decision merely because the clock has advanced. A current-session bar observed before its scheduled open is also unknown. These checks change assurance metadata only, not the saved action, portfolio allocations, or decision clock.

## Advisory and portfolio size

An Enter or Accumulate recommendation without an advisory size now displays **Unspecified** in Analyze. The stored `entry_size` remains null. Existing specified sizes and the existing waiting-action display are preserved.

Authenticated portfolio calculations retain their existing allocations. Their results now include `sizing_source` and `sizing_source_label`. When the portfolio policy supplies its starter fallback, the returned reason explicitly identifies that fallback. The Streamlit sizing matrix is not used.

## Versioning and privacy

The additive object has its own version, `analyze-positional-rs-v1`. The outer public contract remains version 2 because existing clients require that version. OpenAPI moves from 2.0.0 to 2.1.0. Public serialization copies only permitted provenance fields and does not include portfolio or account data.

## Read-only deployed evidence

Observed on 27 December 2026 at approximately 2:22–2:26 PM ET, using unauthenticated GET requests.

- `https://trading-desk-api-ofxs.onrender.com/v1/health` initially timed out. A retry returned `status: ok`, `contract_version: 2`, `engine_version: saved-canonical-output`, and `deployment_revision: 087dcae52817`. This matches the base `main` commit `087dcae52817b060a56700bde0a9d635d770a5ed`.
- The backend `/v1/decisions/NVDA` and the Lovable frontend proxy `/api/public/td/v1/decisions/NVDA` returned identical JSON.
- That NVDA response contained receipt `871aa70958d32b90`, captured `2026-12-25T19:53:27+00:00` (2:53 PM ET), engine `rules-2026.08-d`, action `hold_off`, and `entry_size: null`.
- Its `data_trust` was `{}`, while top-level `executable` was `true`. The Analyze decision section separately reported `stale`, with an age of 47.5 hours. Top-level metadata reported freshness `unknown` and used the receipt capture time as `data_as_of`.
- The displayed size was `0% — wait for an actionable call`, consistent with Hold Off. No versioned Analyze metadata was present, as expected before this change is deployed.
- AAPL returned no canonical decision receipt. MSFT and SPY returned no saved decision.

These observations establish API revision and response agreement for one saved non-entry decision. They do not establish the deployed worker's revision, the deployed frontend's source revision, or deployed behavior for an actionable Enter. No authenticated portfolio, settings, or secrets were read.

## Remaining decisions and release limits

Changing the legacy boolean itself remains a separate compatibility decision. Setting it to false for unknown trust would make the current frontend hide the original recommendation and would affect existing consumers. Retaining it preserves compatibility while the new field states the actual trust.

Choosing a default allocation for an unspecified advisory size, or switching hosted Analyze to completed closes, would change product behavior. Neither change is included. Release requires review and deployment of the backend API, worker, and frontend; merging into the backend's main branch can auto-deploy according to `render.yaml`.

## Release ordering and packaging

This is a plan for a separately authorized release. The implementation retains the session-close correction from `43f62f2`: an unfinished-bar decision becomes unknown and informational when its session closes, until a later refresh records a completed bar.

Merging backend PR #39 into `main` starts a deployment. `render.yaml` enables Render auto-deploy, and `.github/workflows/deployment-verification.yml` triggers the Render deploy hook on every push to `main`. The GitHub worker in `.github/workflows/desk-worker.yml` checks out the default branch on its next scheduled run. Consequently, merging that PR cannot be used as an unpublished staging step, and the API and worker do not have separate release controls in these files.

Recommended order, only after release approval:

1. **Frontend first:** publish [frontend #31](https://github.com/epak2011/tradingdeskinvestments/pull/31). The new frontend reads both old and new API responses. With the old API, missing trust is shown as unknown and the original recommendation remains informational.
2. **Backend API and worker:** merge backend #39, which includes `43f62f2`. Confirm `/v1/health` reports the released revision. The new API can immediately serve existing legacy receipts as unknown; no database migration or backfill is required.
3. **Worker confirmation:** allow any worker run that started before the release to finish. After a normal scheduled run of the new worker, read the resulting public decision and confirm `analyze_contract.recorded_version` is `analyze-positional-rs-v1`, with ticker and SPY provenance. Compare the direct API response with the frontend proxy response.
4. **Close and actionable checks:** confirm that an intraday receipt becomes unknown after its session closes and that a post-close refresh can produce a trusted completed-bar receipt. Check an actionable Enter or Accumulate decision when one naturally exists. Do not create market data or force a recommendation for this check.

The audit and proposal PRs #37 and #38 are not dependencies of the implementation PR, which starts from `main`.

### Mixed-version behavior

| API | Worker receipt | Frontend | Result |
|---|---|---|---|
| Previous | Previous or new | New | The previous API omits the new metadata. The new frontend shows unknown trust and Unspecified for a missing entry size. |
| New | Previous | New | The API derives unknown trust without rewriting the legacy receipt. |
| New | New | Previous | The previous frontend retains its legacy behavior, displays the new size text, and shows trust notices in the existing explanation section. |
| New | New | New | The frontend displays the versioned trust, provenance notices, and advisory-size status beside the recommendation. |

If the worker updates before the API, saved new receipts remain readable by the previous API because the metadata is additive JSON. That interval does not expose the new assurance through the previous API.

### Rollback

If a release must be reversed, restore the backend revision and confirm both the API and subsequent worker runs use it. Keep the new frontend during this rollback because it supports the previous API. Roll back the frontend last if needed. Saved additive metadata can remain in storage; do not rewrite historical receipts. Rolling back the API removes the new public trust and session-close checks, and rolling back the worker stops recording new provenance.

### Local packaging and compatibility verification

- Copied only the files listed in `Dockerfile.api` into an isolated directory and called `/v1/decisions/DEMO` through the FastAPI application with mocked storage and network access disabled. Six synthetic cases returned HTTP 200: legacy, intraday before close, intraday at close, intraday over the weekend, completed close, and blocked. The API did not import the worker or its decision adapter.
- The previous API at `087dcae` returned HTTP 200 for the same legacy and new saved receipts.
- A clean archive of the backend branch imported the worker and ran 72 related tests successfully. The worker workflows check out the full repository. Changed Python modules parse with Python 3.11 syntax; the tests themselves ran on Python 3.12.
- The frontend normalized all six responses from both the new and previous API. Together with related Analyze tests, 79 frontend tests passed. TypeScript and a local production build passed.
- These checks did not build a Docker image or install a separate API-only dependency environment. They are local compatibility checks, not hosted CI.

The existing deployment verification script checks the API revision and the presence of the main Analyze response sections. It does not verify the worker revision or the new `analyze_contract`, so the worker confirmation above remains a separate manual check.

### Separate validation boundary

These checks concern implementation and release compatibility only. They do not validate predictive performance or demonstrate improved returns. Strategy validation remains separate, and existing historical results and frozen research references are unchanged.
