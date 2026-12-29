# App behavior audit

Audit for [#51](https://github.com/epak2011/desk/issues/51). This document records intended behavior, observed behavior, evidence, and a verdict for each area. Fixes live in separate pull requests, each branched from `main`. No threshold, sell policy, or strategy ranking was changed.

## Inspected revisions and evidence

| Item | Value |
| --- | --- |
| Backend `epak2011/desk` `main` | `67614490e9923c1c58fcc14f4dab0767c4ee640f` |
| Frontend `epak2011/tradingdeskinvestments` `main` | `bbd2eb80f937a387f823057de6ec149939e1f109` |
| Audit branch | `cursor/app-behavior-audit-529a` |
| Live API `/v1/health` | `deployment_revision` `67614490e992`, contract 2, contract fingerprint `6b773f6ddfb908fa` |
| Hosted frontend proxy `/api/public/td/v1/health` | Same revision `67614490e992` |
| Hosted frontend commit | Unknown. The site does not expose its build commit. |
| Live Market Outlook | Snapshot `f835fb8ef53fcbcc652926f1`, generated Dec 29, 2026 3:43 PM ET, `enter`, score 3, trusted |
| Live NVDA decision | Captured Dec 29, 2026 1:53 PM ET, `hold_off`, empty `data_trust`, freshness `unknown`, empty `change_summary` |
| Rule label | `rules-2026.08-d` in both `worker.py:73` and `app.py:9521` |
| Local runtime | Python 3.12.3, Node 22.24.0 |

Commands:

- `python3 -m pytest -q -p no:cacheprovider tests`: 653 passed and 7 subtests on `main`; 693 passed with all backend fixes merged locally.
- `npx vitest run --config vitest.customer.config.ts`: 299 passed on `main`; 332 passed with all frontend fixes merged locally.
- `npx tsc --noEmit -p .`: clean with all frontend fixes merged locally.
- `python3 scripts/verify_deployment.py`: succeeded against the live API.
- `gh run list` and `gh run view --log` for `market-briefing.yml`, `desk-worker.yml`, and `forward-paper.yml`.
- Browser checks used Playwright and Chrome against a local fixture API. No production writes, paid model calls, trades, or emails were made.

Verdicts: **PASS**, **Defect** (confirmed defect), **Policy** (ambiguous product policy), **Unverified** (unverified deployment or unavailable evidence). Line numbers refer to the inspected `main` revisions. `BE` is the backend repository and `FE` is the frontend repository.

## Route from backend to the app

```mermaid
flowchart LR
  GH[GitHub Actions desk-worker.yml] --> W[worker.py]
  BR[market-briefing.yml] --> S[briefing_scheduler.py / send_market_briefing.py]
  S --> W
  W --> T[tactical.compute + apply_extension_execution_overlay]
  T --> R[decision_contract.build_decision_receipt]
  R --> DB[(Postgres: rule_outputs, market_snapshots, market_regime_daily, research_reports, user_app_state, refresh_jobs, notification_outbox)]
  W --> DB
  DB --> AR[api_repository.py]
  AR --> PC[public_contract.py v2]
  PC --> API[api_service.py on Render]
  API --> PX[Lovable proxy /api/public/td]
  PX --> CL[client.ts + normalize.ts]
  CL --> UI[Lovable pages]
  UI -- POST refresh --> DB
  DB --> OB[drain_notification_outbox] --> RS[Resend]
  ST[Legacy Streamlit app.py finalize_rule_action_for_ticker] -. reads .-> DB
```

- The hosted decision is produced only by `worker.refresh_market_snapshot` (`worker.py:1265`) and `worker._fresh_tactical_state` (`worker.py:1310`).
- Legacy Streamlit applies extra layers in `finalize_rule_action_for_ticker` (`app.py:7095`): earnings gate, quality drawdown override, support trigger, prior trigger memory, reward/risk gate, and decision matrix. Streamlit reads `rule_outputs` and does not write it.
- Demo fixtures in the frontend are unreachable in a build: `API_BASE_URL` falls back to `/api/public/td`, so `USING_FIXTURES` is always false (`client.ts:76-80`).
- Saved research snapshots are used only for exact matches and are SHA-256 verified (`saved-research.ts`). Bundled release snapshots for the ETF lab, final review, and standalone study are used only on transport errors, 429, or 5xx, and are hash verified.

## Coverage matrix

### 1. Analyze

| ID | Intent | Actual behavior and evidence | Verdict |
| --- | --- | --- | --- |
| A1 | The displayed action comes from deterministic technical rules. | `worker.py:1273-1276` runs `tactical.compute` and `apply_extension_execution_overlay` on two years of adjusted daily bars versus SPY. | PASS |
| A2 | Claude narrative is separate from the action. | `refresh_full_report` (`worker.py:1347`) stores research separately with `modifiers=[]` and `fast=True`. The action is read from the receipt. | PASS |
| A3 | Fundamental and earnings modifiers are identified. | Hosted actions use none. Streamlit applies earnings and quality layers (`app.py:6884`, `7155-7170`). | Policy |
| A4 | Short histories are handled honestly. | With 50 to 199 bars, `ma200` equals the current price (`tactical.py:1426`), so the trend-history trust check passes. | Policy |
| A5 | Relative-strength change compares the same dates. | `bench_hist.iloc[:len(past_hist)]` (`tactical.py:1446`) is positional. When the ticker history is shorter than SPY's, `rs_delta` compares different dates. `relative_strength` (`tactical.py:453`) also uses the last 60 bars by position, which misaligns crypto against SPY. Not fixed because `tactical.py` is frozen by the forward-paper protocol. | Defect (unfixed) |
| A6 | Breakout promotion is deliberate. | Retrospective breakout (`tactical.py:1609-1654`) promotes `watch` or `hold_off` to `enter_now` with setup ≥ 6 and no volume check, up to 15 sessions later. | Policy |
| A7 | Trigger confirmation uses a completed session. | `vol_ratio` uses the latest bar (`tactical.py:1494`), which is partial during market hours. | Policy |
| A8 | Entry trigger text explains why entry is blocked. | `trigger_presentation.py:14` reports `reward_risk_gate_reason` or `primary_risk` as the blocking reason even when neither caused the block. | Policy |
| A9 | Sell rules are explicit. | Only `position_policy.full_exit_reason` produces Exit: price at or below the saved stop, or `avoid` with price below both MA50 and MA200. Trims and raised stops are advisory. | PASS |
| A10 | A holding saved in the app gets a position assessment. | `average_cost` was ignored (`position_management.py:18`). [BE #52](https://github.com/epak2011/desk/pull/52) | Defect |
| A11 | Earnings review applies to hosted holdings. | `event_risk_days` is set only by Streamlit (`app.py:6895-6898`). | Policy |
| A12 | Position advice precedence is intended. | Profitable positions below MA20 get Raise stop before Check exit, even below MA50 and MA200 (`position_management.py`). | Policy |
| A13 | Position assessments require recent data. | `api_repository.py:151-171` requires a receipt within 96 hours and positive price, MA50, and MA200. | PASS |
| A14 | Position colors render. | Backend CSS variables mapped to neutral. [FE #48](https://github.com/epak2011/tradingdeskinvestments/pull/48) | Defect |
| A15 | Served receipts carry data trust and changes. | Empty on live NVDA. [BE #59](https://github.com/epak2011/desk/pull/59) | Defect |
| A16 | Old decisions are marked stale. | `meta.freshness` stayed `unknown` (`public_contract.py:345`). [BE #65](https://github.com/epak2011/desk/pull/65) | Defect |
| A17 | Refresh decision requests new work. | Saved decisions were always returned (`api_repository.py:206`). [BE #55](https://github.com/epak2011/desk/pull/55) | Defect |
| A18 | Research freshness is accurate. | Fingerprint mismatch (`public_contract.py:813`). [BE #53](https://github.com/epak2011/desk/pull/53) | Defect |
| A19 | A budget-skipped research job is reported as skipped. | `worker.py:1354` returns `skipped`, the job succeeds, and `analysis_request` reports ready if an older report exists. | Policy |
| A20 | Stale banner text matches behavior. | `states.tsx:231` says actions needing current prices are disabled, but no control is disabled by `stale`. | Policy |

### 2. Backend to app route

| ID | Intent | Actual behavior and evidence | Verdict |
| --- | --- | --- | --- |
| R1 | One canonical producer for hosted decisions. | Only `worker.py:1299` and `worker.py:1343` write `rule_outputs`. | PASS |
| R2 | Hosted route reaches the inspected backend. | Live API and hosted proxy both report `67614490e992`. | PASS |
| R3 | Hosted frontend matches `main`. | Build commit is not exposed. | Unverified |
| R4 | No silent demo data. | `USING_FIXTURES` cannot be true with the default base URL. | PASS |
| R5 | Analysis job results load. | Nested response misread (`client.ts:385`). [FE #38](https://github.com/epak2011/tradingdeskinvestments/pull/38) | Defect |
| R6 | Research polling works. | Backend poll route rejected (`research-endpoint.ts:2`). [FE #39](https://github.com/epak2011/tradingdeskinvestments/pull/39) | Defect |
| R7 | Empty responses pass through the proxy. | 204 became 502 (`td.$.ts:34`). [FE #40](https://github.com/epak2011/tradingdeskinvestments/pull/40) | Defect |
| R8 | Later updates replace a requested decision. | Requested result was pinned (`use-decision.ts:125`). [FE #51](https://github.com/epak2011/tradingdeskinvestments/pull/51) | Defect |
| R9 | Queued refreshes run promptly. | No on-demand dispatch. The worker ran 100 times from Dec 5 to Dec 29, 45 failed. The latest run, Dec 29 3:42 PM ET, failed with "Database retry cooldown is active." The app stops polling after five minutes. | Unverified |
| R10 | Missing timestamps are not replaced by now. | `response_meta` (`public_contract.py:252`) and `fallbackMeta` (`normalize.ts:75`) substitute the current time for a missing `generated_at`. Current producers always set it. | Policy |

### 3. Market Outlook and email parity

| ID | Intent | Actual behavior and evidence | Verdict |
| --- | --- | --- | --- |
| M1 | App and email use the same snapshot. | The email is rendered from the saved `market_regime_daily` row (`send_market_briefing.py:32`, `worker.py:867`). Later refreshes overwrite that day's row, so the app can move on after the email is sent. | PASS |
| M2 | The snapshot is identifiable in both. | App shows `snapshot_id` (`market.tsx:665`); email did not. [BE #66](https://github.com/epak2011/desk/pull/66) | Defect |
| M3 | Stance labels match. | `wait` was missing in both. [BE #63](https://github.com/epak2011/desk/pull/63), [FE #47](https://github.com/epak2011/tradingdeskinvestments/pull/47) | Defect |
| M4 | Horizon and score match. | Both use 2–12 weeks and days–2 weeks. Score is the same field; the app shows `/5` (`market.tsx:356`) while the score can be negative. | PASS |
| M5 | Changes match. | A missing comparison showed "No change" in the app. [FE #47](https://github.com/epak2011/tradingdeskinvestments/pull/47) | Defect |
| M6 | Economic backdrop is shared; crypto cycle stays in crypto context. | Email background cell showed the crypto cycle. [BE #61](https://github.com/epak2011/desk/pull/61) | Defect |
| M7 | Crypto sentiment stays in crypto context. | Crypto Fear & Greed changes the market score and timing (`worker.py:402-422`). The email footer labels it as a crypto proxy. | Policy |
| M8 | VIX drop formula. | `peak5/last-1` (`worker.py:261`) makes the 20% threshold equal a 16.7% drop. Changing it changes a threshold. | Policy |
| M9 | Estimated BTC dominance is labeled. | Fixed 55.0 (`worker.py:460`) shown without a label. [FE #52](https://github.com/epak2011/tradingdeskinvestments/pull/52). Whether to source a live value is open. | Defect |
| M10 | Check time is distinct from capture time. | "Snapshot updated" and "Page checked" are separate (`market.tsx:308-315`). | PASS |
| M11 | Source dates are distinct from capture time. | `data_as_of` equals `generated_at` (`worker.py:686`). Per-input observation dates are in `data_trust.observations`. | Policy |
| M12 | Missing or stale inputs do not look fresh. | `audit_snapshot` blocks missing or stale required inputs (`market_briefing.py:47`). Age is recomputed on read (`public_contract.py:916`). Missing or future timestamps reported fresh; fixed in [BE #65](https://github.com/epak2011/desk/pull/65). | Defect |
| M13 | Shared refresh can be polled by any requester. | Second requester got 404. [BE #57](https://github.com/epak2011/desk/pull/57) | Defect |
| M14 | Missing crypto data does not force constant refreshes. | An empty crypto snapshot triggers `force_crypto_upgrade` on every worker run (`worker.py:1612`). | Policy |
| M15 | T1 warning appears in the email alert bar. | The bar looks for `FIRING` (`legacy_email_template.py:212`); T1 only uses `WARNING`. T1 is still shown as a badge. | Policy |

### 4. Daily briefing delivery

| ID | Intent | Actual behavior and evidence | Verdict |
| --- | --- | --- | --- |
| E1 | 9:20 AM ET with DST. | `briefing_scheduler.phase` uses `America/New_York`. Checked 9:19 and 9:20 ET in July and December. | PASS |
| E2 | Freshness gate before sending. | `validate_for_delivery` requires ≤ 30 minutes, same ET day, and a trusted audit (`market_briefing.py:81`). | PASS |
| E3 | No duplicate sends. | `delivery_key` per recipient and day, `ON CONFLICT (digest_key) DO NOTHING`, `SKIP LOCKED` claims, provider idempotency key `notification-{id}`. | PASS |
| E4 | Success only after provider acceptance. | Rows become `sent` only after Resend returns an id (`email_delivery.py:79`, `worker.py:790`). The workflow itself reported success with nothing sent. [BE #62](https://github.com/epak2011/desk/pull/62) | Defect |
| E5 | Retries. | Three attempts; a stuck `sending` row is reclaimed after five minutes (`backend_layer.py:432`). | PASS |
| E6 | Runs happen on time. | Dec 24, 25, and 29 sent at 9:20 ET. Dec 28 had no run between 3:15 AM and 2:03 PM ET, so no briefing was sent. Skipped runs report success. | Unverified |
| E7 | Catch-up recovers a missed send. | Works if no row was queued. An expired or failed row for that day blocks replacement because of `ON CONFLICT DO NOTHING`. | Policy |
| E8 | Market holidays. | Weekday holidays send; Dec 25 was sent. | Policy |
| E9 | Research content is present. | Dec 24, 25, and 29 reported `provider_unavailable`; the email labels the feed-summary fallback. | Unverified |
| E10 | Delivery receipts. | Provider acceptance is stored. Inbox delivery webhooks are not tracked. | Unverified |
| E11 | One user's preferences cannot break delivery. | Unvalidated preferences reached boolean casts. [BE #64](https://github.com/epak2011/desk/pull/64) | Defect |

### 5. Strategy Lab

| ID | Intent | Actual behavior and evidence | Verdict |
| --- | --- | --- | --- |
| S1 | Same money, dates, and deposits as SPY and QQQ. | Every row uses the same `dates` and `_cash_flows` (`fund_simulator.py:49-104`). | PASS |
| S2 | Defaults and custom inputs. | Defaults 2011-01-03, $10,000, 100% QQQ. Custom inputs are validated on both sides. | PASS |
| S3 | Monthly and annual deposits. | First observed session of each later month or January (`fund_simulator.py:56`). | PASS |
| S4 | First eligible execution. | First trading close on or after the start date. | PASS |
| S5 | Dividends and splits. | Adjusted closes (`scripts/strategy_coverage/refresh_funds.py:51`). | PASS |
| S6 | Wealth, return, and profit are distinct. | `final_value`, time-weighted `total_return_pct`, and `profit = value - contributed`. | PASS |
| S7 | Flow-adjusted performance, CAGR, drawdown. | Independent recomputation for 2020-01-02 to 2021-06-30, $10,000 plus $500 monthly in QQQ matched: $27,858.82, $18,500 contributed, 65.2998% time-weighted return, 2021 partial. | PASS |
| S8 | Partial years are labeled and excluded. | `partial_years` and `completed_years` (`fund_simulator.py:104-111`); "(partial)" label (`fund-builder.tsx:722`); CAGR hidden with no completed years (`fund-builder.tsx:391`). | PASS |
| S9 | Fees are not charged twice. | `fund_expenses.py:11` discloses embedded expenses only. | PASS |
| S10 | Distinct benchmark colors and labels. | Labels are distinct. Colors encode ahead or behind (`fund-builder.tsx:350-361`), so two lines can share a color. | Policy |
| S11 | Saved snapshot precedence. | Exact-match, hash-verified saved responses; deposit plans always use the engine. | PASS |
| S12 | Validation and unsupported dates. | Rejected by `fund_simulator.py:88-96` and `fund-builder.tsx:93-110`. Server errors are shown generically (`fund-builder.tsx:290`). | PASS |
| S13 | Cache keys. | `["fund-scenario", applied]` includes every input. | PASS |
| S14 | Missing QQQ or January holdings are never filled by scaling. | Fund prices require all four series (`fund_simulator.py:44`). January and YTD require each series (`january_comparison.py:14`, `strategy_coverage.py:15`). | PASS |
| S15 | Typed amount is used. | Shared amount replaced it. [FE #50](https://github.com/epak2011/tradingdeskinvestments/pull/50) | Defect |
| S16 | YTD results match the topic. | January archive leaked into other topics. [FE #44](https://github.com/epak2011/tradingdeskinvestments/pull/44) | Defect |
| S17 | Legacy links keep their view. | [FE #49](https://github.com/epak2011/tradingdeskinvestments/pull/49) | Defect |
| S18 | Independent controls. | On the leverage topic, `fund-builder.tsx` and `etf-lab.tsx` share `frequency` and `log` keys. | Policy |

### 6. Watchlist, alerts, and user state

| ID | Intent | Actual behavior and evidence | Verdict |
| --- | --- | --- | --- |
| U1 | Private state is scoped to the verified user. | `user_state_store` keys on `user_id` from `current_identity`. Public decisions carry no position data (`api_repository.py:137`). | PASS |
| U2 | Job status is private to the requester. | `analysis_request` and `idea_request` check `requested_by`. | PASS |
| U3 | System health does not expose other users. | [BE #54](https://github.com/epak2011/desk/pull/54) | Defect |
| U4 | Browser caches are per account. | [FE #42](https://github.com/epak2011/tradingdeskinvestments/pull/42) | Defect |
| U5 | No duplicate alerts. | One event per kind and ticker (`attention_engine.py`). | PASS |
| U6 | Stale actions do not raise alerts. | [BE #56](https://github.com/epak2011/desk/pull/56) | Defect |
| U7 | Critical alerts come first. | [FE #43](https://github.com/epak2011/tradingdeskinvestments/pull/43) | Defect |
| U8 | Watchlist tickers are refreshed on schedule. | [BE #58](https://github.com/epak2011/desk/pull/58). Existing tickers are not backfilled. | Defect |
| U9 | Edits preserve saved holdings. | [FE #41](https://github.com/epak2011/tradingdeskinvestments/pull/41) | Defect |
| U10 | Background jobs keep concurrent edits. | [BE #60](https://github.com/epak2011/desk/pull/60) | Defect |
| U11 | Concurrent workspace writes are atomic. | `patch_workspace` (`api_repository.py:311`) reads and writes without a lock. The revision check catches most conflicts. | Policy |
| U12 | Queue deduplication and retries. | Decision and research requests use `dedupe_active=False` so each requester owns a job. Failed jobs are not retried automatically; stuck jobs are requeued after 30 minutes. | Policy |
| U13 | State survives refresh and relogin. | Workspace is stored in Postgres per user. | PASS |
| U14 | Daily digest uses current decisions. | `queue_daily_user_digests` reads legacy `ticker_snapshots` (`worker.py:824`) with no freshness check and includes engine alerts for every subscriber. | Policy |
| U15 | Watchlist rows show freshness. | The freshness column is disabled (`watchlist.tsx:151`). | Policy |

### 7. Research fidelity

| ID | Intent | Actual behavior and evidence | Verdict |
| --- | --- | --- | --- |
| F1 | Version and hash identify the implementation. | `engine_provenance` (`engine_evaluation.py:833`) fingerprints code. Replays store `code_sha256` and manifests (`backtest_runner.py:331`). | PASS |
| F2 | Signal date and benchmark align. | `_entry_date` uses the UTC date (`engine_evaluation.py:99`). Stock return starts at the logged price while the benchmark starts at that day's close (`engine_evaluation.py:126`, `179-183`). | Policy |
| F3 | Next-open timing. | Signals at close fill at the next open (`backtest_runner.py:93`). | PASS |
| F4 | Benchmark start aligns with strategy start. | Benchmarks buy at the first session open; the strategy can enter at the second open at the earliest (`backtest_runner.py:375`, `425`). | Policy |
| F5 | Starter sizing, trims, raised stops, re-entry are disclosed. | Full sleeve, frozen stop, re-entry on a later signal. Limitations disclose no trims or raised stops (`backtest_runner.py:354`). Starter sizing is not disclosed. | Policy |
| F6 | Approximate replay is not called exact. | `evidence_type` is `retrospective_technical_simulation`. `scripts/replay_cached_dataset.py:29` hardcodes "full-state equivalence checks passed". | Policy |
| F7 | Year counts are not described as percentages of stocks. | `academic-stocks.tsx:313`, `published-research.tsx:288`. | PASS |
| F8 | Published performance evidence is displayed. | [FE #46](https://github.com/epak2011/tradingdeskinvestments/pull/46), [FE #45](https://github.com/epak2011/tradingdeskinvestments/pull/45) | Defect |
| F9 | Validation entries always have a stop. | A gap below the stop opens a position without one (`validation_engine.py:137-141`). | Policy |
| F10 | Forward paper split accounting during catch-up. | Yahoo `auto_adjust=False` history is split-adjusted. Catching up across a split applies the split again (`scripts/run_forward_paper.py`, `forward_paper.py:51`). Frozen by protocol. | Defect (unfixed) |
| F11 | Forward paper evidence is complete. | Latest run: `incomplete`, 35 sessions, 2,200 missing observations. | Unverified |

## Analyze action precedence

### Entry action

| Order | Rule | Result | Source |
| --- | --- | --- | --- |
| 1 | Fewer than 50 bars | No decision | `tactical.py:1418` |
| 2 | 20-day average range below 1.5% | `hold_off` | `tactical.py:723` |
| 3 | Price < MA200, RS < 0.9, `rs_delta` < 0.01, `tech_delta` ≤ 0, not accumulation-eligible | `avoid` | `tactical.py:729` |
| 4 | Bullish, setup ≥ 8.5, and not extended or momentum exception | `enter_now` | `tactical.py:773` |
| 5 | Other bullish | `watch` | `tactical.py:777` |
| 6 | Everything else | `hold_off` | `tactical.py:786` |
| 7 | `watch` and price ≥ 1.003 × buy level with confirmation | `enter_now` | `tactical.py:1564` |
| 8 | `watch` or `hold_off`, price > MA50, RS ≥ 1, setup ≥ 6, prior 20-day breakout held within 15 sessions | `enter_now` | `tactical.py:1609` |
| 9 | `enter_now` with medium extension warning | `enter_now`, starter size | `tactical.py:1283` |
| 10 | `enter_now` with high warning and weak confirmation or reward/risk < 1.5 | `watch` | `tactical.py:1309` |
| 11 | `enter_now` with high warning otherwise | `accumulate`, starter size | `tactical.py:1330` |

Extended means more than 12% above MA50 and more than 8% above MA100. The momentum exception needs setup ≥ 9, RS ≥ 1.10, and `rs_delta` ≥ 0.01, `tech_delta` ≥ 1, or volume ratio ≥ 1.2. The reward/risk gate below 1.2 only records a reason (`tactical.py:1733`).

### Held position

| Order | Condition | Result |
| --- | --- | --- |
| 1 | No saved holding or no entry price | Needs position |
| 2 | Receipt missing, blocked, older than 96 hours, or missing price or moving averages | Refresh required |
| 3 | Entry below 0.2× or above 5× price | Fix holding entry or Confirm entry |
| 4 | Price ≤ saved stop | Exit |
| 5 | `avoid` and price below MA50 and MA200 | Exit |
| 6 | `event_risk_days` 0–2 (Streamlit only) | Review after earnings |
| 7 | Price ≥ saved target | Take profit |
| 8 | ≥ 2R and (> 15% above MA50 or RSI ≥ 70) | Trim |
| 9 | ≥ 1.2R and trend intact | Raise stop |
| 10 | Within 3% of stop | Respect stop |
| 11 | Profitable and below MA20 | Raise stop |
| 12 | Trend intact | Hold |
| 13 | Otherwise | Check exit |

## Refresh lifecycle

| Step | Behavior | Source |
| --- | --- | --- |
| Read | Page reads the saved snapshot | `api_repository.decision`, `regime` |
| Request | Signed-in user posts a refresh; a `refresh_jobs` row is queued | `api_repository.py:180-288` |
| Schedule | `desk-worker.yml` cron every 5 minutes 13:05–21:55 UTC on weekdays and hourly at :17 | `.github/workflows/desk-worker.yml` |
| Claim | `FOR UPDATE SKIP LOCKED`, up to 10 jobs or 180 seconds | `backend_layer.py:1624` |
| Execute | Worker computes and upserts the snapshot | `worker.py:655`, `1265`, `1347` |
| Poll | App polls every 3–4 seconds for up to 5 minutes | `use-decision.ts`, `use-engine-refresh.ts` |
| Finish | App shows the returned or re-read snapshot | `use-decision.ts` |
| Recover | Stuck running jobs requeue after 30 minutes | `backend_layer.py:1250` |

## Email lifecycle

| Step | Behavior | Source |
| --- | --- | --- |
| Start | UTC crons on weekdays plus a backup after each scheduled worker run | `market-briefing.yml` |
| Gate | 4:00–9:20 ET prepares; 9:20–10:30 ET sends; otherwise skip | `briefing_scheduler.py` |
| Prepare | At 9:10 ET refresh the snapshot without sending | `briefing_scheduler.py` |
| Send | At 9:20 ET reuse a valid snapshot or refresh | `send_market_briefing.py:32` |
| Validate | ≤ 30 minutes old, same ET day, trusted inputs | `market_briefing.py:81` |
| Queue | One frozen message per recipient per day, expiring 10:30 ET | `worker.py:867` |
| Deliver | Claim, send with idempotency key, store provider id | `worker.py:770` |
| Retry | Up to three attempts on later drains | `backend_layer.py:432` |
| Recover | Operator catch-up before 4:30 PM ET | `send_market_briefing.py:145` |

## Defects

Each regression test failed on `main` and passed with the fix.

| PR | Severity | User impact | Location | Reproduction | Expected | Actual | Test |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [BE #52](https://github.com/epak2011/desk/pull/52) | High | Stop exits hidden for app-saved holdings | `position_management.py:18` | Holding with only `average_cost` | Assessment | Needs position | `tests/test_holding_average_cost.py` |
| [BE #54](https://github.com/epak2011/desk/pull/54) | High | Other users' job details exposed | `api_repository.py:714` | Global job from another user | Redacted job | Raw result and error | `tests/test_system_health_privacy.py` |
| [FE #42](https://github.com/epak2011/tradingdeskinvestments/pull/42) | High | Previous account's data visible after switching | `queries.ts:56` | Two accounts, same tab | Separate cache keys | Shared keys | `account-scoped-cache.test.ts` |
| [FE #38](https://github.com/epak2011/tradingdeskinvestments/pull/38) | High | New analyses fail to load | `client.ts:385` | Job with nested decision response | Decision shown | Load failure | `analysis-job-result.test.ts` |
| [BE #53](https://github.com/epak2011/desk/pull/53) | High | Research always stale | `public_contract.py:813` | Report with fundamentals | Fresh | Stale | `tests/test_research_fingerprint.py` |
| [BE #55](https://github.com/epak2011/desk/pull/55) | High | Refresh does nothing | `api_repository.py:206` | Old saved decision | Queued job | Saved decision | `tests/test_stale_decision_refresh.py` |
| [BE #56](https://github.com/epak2011/desk/pull/56) | High | Alerts from old decisions | `api_repository.py:433` | 30-day-old receipt | No actionable alert | Alert | `tests/test_attention_freshness.py` |
| [BE #65](https://github.com/epak2011/desk/pull/65) | High | Old decisions not flagged | `public_contract.py:345` | Three-day-old receipt | `stale` | `unknown` | `tests/test_read_time_freshness.py` |
| [BE #64](https://github.com/epak2011/desk/pull/64) | High | One account can stop all email | `api_repository.py:321`, `backend_layer.py:528` | Malformed preference | Rejected | Stored | `tests/test_notification_preference_validation.py` |
| [BE #62](https://github.com/epak2011/desk/pull/62) | High | Missed briefings reported as success | `send_market_briefing.py:163` | Nothing sent | Failure | Success | `tests/test_briefing_delivery_check.py` |
| [BE #60](https://github.com/epak2011/desk/pull/60) | High | Workspace edits lost | `worker.py:1971` | Edit during idea job | Edit kept | Overwritten | `tests/test_idea_job_workspace.py` |
| [FE #41](https://github.com/epak2011/tradingdeskinvestments/pull/41) | High | Holding fields dropped | `normalize.ts:755` | Edit one holding | Others unchanged | Legacy fields removed | `preserve-holdings.test.ts` |
| [BE #58](https://github.com/epak2011/desk/pull/58) | Medium | New watchlist tickers go stale | `api_repository.py:410` | Add ticker | Registered for refresh | Not registered | `tests/test_watchlist_refresh_sync.py` |
| [BE #59](https://github.com/epak2011/desk/pull/59) | Medium | No trust or change data | `worker.py:1285` | Worker refresh | Trust and changes | Empty | `tests/test_worker_decision_receipt.py` |
| [FE #39](https://github.com/epak2011/tradingdeskinvestments/pull/39) | Medium | Research polling fails | `research-endpoint.ts:2` | Backend poll URL | Polled | Rejected | `research-poll-path.test.ts` |
| [FE #40](https://github.com/epak2011/tradingdeskinvestments/pull/40) | Medium | Watchlist removal looks failed | `td.$.ts:34` | 204 upstream | 204 | 502 | `proxy-empty-response.test.ts` |
| [FE #43](https://github.com/epak2011/tradingdeskinvestments/pull/43) | Medium | Critical alerts hidden | `daily-workflow-display.ts:4` | Critical plus others | Critical first | Critical last | `critical-alert-order.test.ts` |
| [FE #51](https://github.com/epak2011/tradingdeskinvestments/pull/51) | Medium | Later Analyze updates hidden | `use-decision.ts:125` | Refresh then refetch | New data | Old data | `decision-refetch.test.tsx` |
| [BE #57](https://github.com/epak2011/desk/pull/57) | Medium | Second user's market refresh fails | `api_repository.py:293` | Join active refresh | Status | 404 | `tests/test_shared_regime_poll.py` |
| [BE #61](https://github.com/epak2011/desk/pull/61) | Medium | Email backdrop differs from app | `legacy_email_template.py:125` | Render briefing | Economic backdrop | Crypto cycle | `tests/test_email_economic_backdrop.py` |
| [BE #63](https://github.com/epak2011/desk/pull/63) | Medium | Wait shown as Unavailable | `legacy_email_template.py:118` | `wait` action | Wait | Unavailable | `tests/test_email_wait_outlook.py` |
| [FE #47](https://github.com/epak2011/tradingdeskinvestments/pull/47) | Medium | Missing wait headline; false "No change" | `display.ts:132` | `wait`, null change | Wait, Comparison unavailable | None, No change | `outlook-wait-display.test.ts` |
| [FE #44](https://github.com/epak2011/tradingdeskinvestments/pull/44) | Medium | Wrong YTD results | `strategy-coverage.ts:77` | Archive then pullback | No January group | January group | `archive-ytd-scope.test.ts` |
| [FE #50](https://github.com/epak2011/tradingdeskinvestments/pull/50) | Medium | Wrong investment amount | `fund-builder.tsx:68` | Type applied amount | Typed amount | Shared amount | `fund-amount-draft.test.tsx` |
| [FE #45](https://github.com/epak2011/tradingdeskinvestments/pull/45) | Medium | Owner replay hidden | `calibration.tsx:88` | Load cases | Replay shown | Unpublished | `calibration-case-evidence.test.tsx` |
| [FE #46](https://github.com/epak2011/tradingdeskinvestments/pull/46) | Medium | Calendar returns unavailable | `performance-display.ts:10` | Dated return objects | Returns shown | Unavailable | `performance-evidence.test.tsx` |
| [BE #66](https://github.com/epak2011/desk/pull/66) | Low | Email cannot be matched to snapshot | `legacy_email_template.py:210` | Render with id | Id shown | Absent | `tests/test_email_snapshot_id.py` |
| [FE #52](https://github.com/epak2011/tradingdeskinvestments/pull/52) | Low | Estimate shown as observed | `market.tsx:1083` | Estimate flag | Labeled | Unlabeled | `btc-dominance-estimate.test.ts` |
| [FE #48](https://github.com/epak2011/tradingdeskinvestments/pull/48) | Low | Position colors neutral | `position-assessment.ts:146` | CSS variable color | Mapped tone | Neutral | `position-tone.test.ts` |
| [FE #49](https://github.com/epak2011/tradingdeskinvestments/pull/49) | Low | Legacy link jumps away | `customer-comparison.ts:158` | Change setting on legacy link | Same view | Default view | `legacy-strategy-link.test.ts` |

Frontend tests are under `src/lib/trading-desk/` except `src/components/strategies/fund-amount-draft.test.tsx`.

### Unfixed defects

| ID | Severity | Location | Reproduction | Expected | Actual | Why unfixed |
| --- | --- | --- | --- | --- | --- | --- |
| A5 | Medium | `tactical.py:1446` | Ticker history shorter than SPY history | Benchmark sliced to the same dates | Benchmark sliced by position from the start | `tactical.py` is hashed by `research/forward-paper-110-v4.json` |
| F10 | Medium | `scripts/run_forward_paper.py`, `forward_paper.py:51` | Missed session followed by a split before the next run | Split applied once | Split applied twice | Both files are frozen by the same protocol |

## Owner decisions

1. Whether hosted Analyze should adopt any Streamlit layers, especially the earnings gate (A3, A11).
2. Whether retrospective breakout promotion and intraday volume confirmation are intended (A6, A7).
3. Whether short histories should produce decisions (A4).
4. Whether Raise stop should outrank Check exit below the long moving averages (A12).
5. Whether crypto Fear & Greed belongs in the market score (M7).
6. Whether to correct the VIX drop formula and its threshold (M8).
7. Whether to source live BTC dominance (M9).
8. Whether briefings should send on market holidays (E8).
9. How to make scheduled runs reliable and alert on missed briefings (R9, E6).
10. Whether the daily digest should use current API alerts and who receives engine alerts (U14).
11. Whether to start a new forward-paper protocol to fix A5 and F10.
12. Whether the one-day stale limit is right for weekends (A16).
13. Whether research evaluation should align entry timing with the benchmark (F2, F4).

## Limitations

- The audit runner could not post comments on issue #51 because the available credentials were refused. Coordination is on the audit pull request.
- Production database contents, Render settings, Lovable build settings, and provider dashboards were not inspected.
- Browser checks used a fixture API.
- Backend CI runs only on pushes to `main`; the frontend has no CI workflow.
