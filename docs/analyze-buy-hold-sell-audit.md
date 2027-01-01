# Analyze buy/hold/sell engine audit

Prepared 24 December 2026. Source revision audited: `087dcae52817b060a56700bde0a9d635d770a5ed` on `main`.

This document is a hosted-source rule map and a replay-fidelity contract. It maps GitHub `main` source. It does not establish deployed website or backend parity. It does not change trading rules, add strategies, publish production, or invent receipts, fills, or prices. It is not an investment recommendation.

Requested by Codex on [desk pull request 36](https://github.com/epak2011/desk/pull/36#issuecomment-8037503677), after the earlier coordination note on [desk pull request 35](https://github.com/epak2011/desk/pull/35#issuecomment-8036769982): trace hosted-source buy/wait/hold/trim/stop/sell behavior and verify replay fidelity before any tuning. The original request used “live”; this document maps source and does not treat that wording as deployed-parity proof. January Strategy Lab work is a separate task and is not treated as completion of this audit.

## Scope and evidence boundary

| Item | This audit |
|---|---|
| Hosted Analyze source on `main` | Read and mapped |
| Legacy Streamlit finalization in `app.py` | Mapped as a separate, non-hosted path |
| Deployed Render / Lovable receipt parity | Not re-verified |
| Production database receipts | Not read |
| Historical price tapes or new P&L | Not recomputed |
| Saved November 2026 fidelity summaries | Cited only as prior named-convention evidence |
| User holdings, settings, or trades | Not inspected |

Public copy already states that Trading Desk does not execute trades (`public_contract.methodology_payload`). Every “buy”, “hold”, “trim”, or “sell” below is an advisory label or a research convention. None of these labels is a broker order.

## 1. Hosted-source rule map

### 1.1 Hosted Analyze route

The hosted Analyze page reads saved worker output. It does not recompute rules in the API process.

```
Yahoo 2-year daily, auto-adjusted
  -> worker.refresh_market_snapshot
  -> tactical.compute
  -> tactical.apply_extension_execution_overlay
  -> decision_contract.build_decision_receipt
  -> saved market_snapshots + rule_outputs
  -> GET /v1/decisions/{ticker}
  -> public_contract.decision_payload + analyze_page_payload
```

Evidence:

- `worker.refresh_market_snapshot` downloads `period="2y"`, `interval="1d"`, `auto_adjust=True`, runs `tactical.compute`, then `apply_extension_execution_overlay`, then builds and stores the receipt.
- `GET /v1/decisions/{ticker}` calls `api_repository.decision`, which reads `rule_outputs`, `research_reports`, `pm_memos`, and `market_snapshots`. Missing rows return not-found. The handler does not call `tactical.compute`.
- `POST /v1/decisions/{ticker}/requests` returns the saved decision when a receipt exists. Otherwise it queues a `market_snapshot` job.
- Research refresh is a separate authenticated job. `refresh_full_report` recomputes the same tactical path, then writes research. It does not apply Streamlit quality or matrix overlays, and it does not change the canonical action from research text.
- Idea-candidate refresh uses `refresh_market_snapshot`, so those rows inherit the hosted path.

Legacy Streamlit finalization is **not** on this hosted route. `app.finalize_rule_action_for_ticker` is called from Streamlit Analyze, Watchlist, and sidebar code only. Worker, API, public contract, `backtest_runner`, and the November 2026 fidelity reconstruction do not import it.

This audit did not open the deployed website or compare a current Render receipt to GitHub `main`. Source mapping is not deployment-parity proof.

### 1.2 What `tactical.compute` emits

`tactical.compute` returns `None` below 50 observations. Before 200 bars, MA200 falls back to the current last price. Relative strength uses the last `n = min(len(ticker), len(bench), 60)` closes **by position**, not by aligned dates:

```453:459:tactical.py
def relative_strength(ticker_hist, bench_hist):
    n = min(len(ticker_hist), len(bench_hist), 60)
    if n < 2:
        return 1.0
    t_ret = ticker_hist["Close"].iloc[-1] / ticker_hist["Close"].iloc[-n]
    b_ret = bench_hist["Close"].iloc[-1] / bench_hist["Close"].iloc[-n]
    return float(t_ret / b_ret)
```

`tech_delta` and `rs_delta` compare the current window with the same history sliced ten bars earlier. The benchmark slice is positional (`bench_hist.iloc[:len(past_hist)]`), so a date mismatch between the ticker and SPY series is inherited.

`tactical_action` can emit only `enter_now`, `watch`, `hold_off`, or `avoid`:

| Order | Condition | Action |
|---|---|---|
| Tier 1 | 20-day average true range below 1.5% of price | `hold_off` |
| Tier 2.1 | Price below MA200, RS < 0.9, RS delta < 0.01, technical delta <= 0, and not accumulation-eligible | `avoid` |
| Bullish path | Setup score >= 8.5 and not extended, or the momentum exception | `enter_now` |
| Bullish path | Setup score < 8.5, or extended without the exception | `watch` |
| Fall-through | Every other case | `hold_off` |

Extension for the base gate is price more than 12% above MA50 and more than 8% above MA100 when MA100 exists; otherwise more than 15% above MA50. The momentum exception requires setup >= 9.0, RS >= 1.10, and at least one of RS delta >= 0.01, technical delta >= 1.0, or volume ratio >= 1.2.

After the base action, `compute` can promote `watch` to `enter_now` when a named trigger has fired and held, or when a retrospective 20-day resistance breakout in the last 15 sessions is still held. Those promotions still require the later overlay.

`compute` also writes entry, stop, targets, and reward/risk. For `enter_now`, entry is the last price. For `watch` with a buy-above level, entry is that projected trigger. Stop is the trigger abort level when present; otherwise `anchor * (1 - max(2 * ATR%, 3%))`. Reward/risk below 1.0 or 1.2 sets a warning flag. `compute` does **not** change the action for thin reward/risk, and it does **not** set `entry_size`.

Shadow fields `entry_trigger_fired` and `entry_level_held` are recorded. They do not change the hosted action. Entry-event capture is also shadow-only.

### 1.3 Hosted overlay after `compute`

`apply_extension_execution_overlay` runs only when the action is still `enter_now` and the RSI/extension warning is present. The warning requires RSI >= 75 and either +8% versus MA20 or +12% versus MA50.

| Overlay case | Hosted result |
|---|---|
| Medium stretch | Action stays `enter_now`; `entry_size` becomes `starter` |
| High stretch and weak confirmation or reward/risk < 1.5 | Action becomes `watch`; `entry_size` becomes `none` |
| High stretch with confirmation and reward/risk >= 1.5 | Action becomes `accumulate`; `entry_size` becomes `starter` |
| No warning, or action is not `enter_now` | State unchanged, including a missing `entry_size` |

On the hosted path, `accumulate` is produced only by this high-stretch overlay. The quality A/B upgrade from Avoid to Accumulate exists in `tactical.apply_accumulation_override`, but that function is called only from Streamlit finalization.

### 1.4 Actions the hosted Analyze page can show

Public Analyze labels come from the saved receipt action: Enter, Accumulate, Watch, Hold Off, Avoid. Methodology copy describes Accumulate as “adding to existing exposure.” The hosted engine uses Accumulate as a staged starter after extreme extension, not as a portfolio add rule.

Research, quality tier, earnings date, and Claude commentary travel with the Analyze payload. They do not rewrite `decision.action`.

### 1.5 Sizing

Hosted sizing is incomplete.

| Surface | What it does | What it does not do |
|---|---|---|
| `tactical.compute` | Leaves `entry_size` unset | Does not choose starter / normal / full |
| Extension overlay | Sets `starter` or `none` only when the overlay applies | Does not size an ordinary Enter |
| Receipt | Copies whatever `entry_size` is present; flags `entry_size_missing` when Enter/Accumulate has none | Does not invent a size |
| Analyze page | Shows receipt or rule `entry_size`; wait actions with no size become `0% — wait for an actionable call` | Does not fill a missing Enter size |
| `GET /v1/decisions/{ticker}` | Returns an empty `portfolio_context` object | Does not apply account caps |
| Authenticated `GET /v1/portfolio` | Calls `portfolio_context.portfolio_recommendation` | Does not change the rules action |
| Streamlit matrix | Sets `full` / `normal` / `starter` / `none` from reward/risk and quality | Not used by hosted Analyze |

Portfolio recommendation, when used, is advisory:

- Non-entry actions suggest 0%.
- Missing `entry_size` defaults to `starter`.
- Fractions of the allowed position cap: starter 25%, normal 50%, full 100%.
- Default cap 25% of account, default account $100,000, default risk per trade 1%, sector limit 35%.
- Incremental weight is the minimum of the sized cap, remaining sector room, remaining position room, and stop-based risk budget.
- Saved holdings, prices, and settings change the number. Those personal inputs are not part of a public Analyze receipt.

A hosted Enter can therefore be actionable while Analyze shows no size, while the receipt records `entry_size_missing`, and while portfolio math silently treats the missing size as a starter.

The saved November 2026 coverage file `source-coverage-summary.csv` reports `actionable_missing_display_size` on 501 names: median 464 sessions, maximum 823, total 227,441. That file is prior reconstructed-source evidence, not a new replay in this audit. It is consistent with the hosted path leaving ordinary Enter sizes unset.

### 1.6 Stops, trims, hold, and sell

Public Analyze is an entry/wait surface. Hold, trim, raise-stop, and exit live on a separate authenticated read: `GET /v1/positions/{ticker}/assessment`.

That read requires a saved holding, a receipt no older than 96 hours, and finite price, MA50, and MA200. Missing `stop_price` or `target1_price` is reported; the read still runs. `calendar_sale` is always false.

`position_policy.full_exit_reason` is the only deterministic full-exit test:

1. Saved stop exists and price is at or below that stop → `invalidation`.
2. Else action is `avoid` and price is below both MA50 and MA200 → `structural`.
3. Avoid alone is not a sell.

`position_management.position_management_read` then maps that result, plus holding P/L, to advisory actions:

| Advisory action | Code condition | Unspecified field |
|---|---|---|
| Exit | Broken saved stop, or structural Avoid | Whether the user re-underwrites |
| Review after earnings | `event_risk_days` in 0..2 | Hold versus trim |
| Take profit | Target hit and extended or RSI >= 70 | Trim 1/3 versus 1/2; trail rule |
| Take profit | Target hit otherwise | “Some” profit versus a new stop price |
| Trim | At least 2R and stretched | Fraction and trail level |
| Raise stop | At least 1.2R and trend intact | Breakeven versus “higher technical level” |
| Respect stop | Price within 3% of stop | Reduce now versus let the stop work |
| Raise stop | Profitable and price below MA20 | Tighten versus trim |
| Hold | Trend intact | None beyond the saved stop |
| Check exit | Trend support weakening | Any trade |

The module docstring states that advisory trims are not backtest exits. `research_protocol.execution_instruction` refuses a trim or add without an explicit fraction, and refuses a raised stop without an explicit price. Exit and hold are the only kinds treated as executable without those extras.

Hosted worker receipts do not set `event_risk_days`. Streamlit’s earnings gate writes that field. On the hosted assessment path, “Review after earnings” therefore does not fire unless some other saved field supplies `event_risk_days`. This audit did not inspect deployed holding payloads.

Stops shown on Analyze (`execution_plan.stop`, receipt invalidation) are setup levels from the current rule state. A holding’s saved `stop_price` is a separate user or earlier-receipt field. The hosted source path does not automatically copy a later Analyze stop onto an open holding.

### 1.7 Execution time

The hosted desk never sends an order. Timing still matters because labels can change during the session.

| Clock | Hosted behavior |
|---|---|
| Input bar | Last row of a 2-year Yahoo daily download. During U.S. cash hours that last row can be an unfinished session. `compute` uses that last close as `price`. |
| Completed-session rule | Only the shadow hold check excludes today’s date. The hosted source action does not. |
| Watchlist refresh | GitHub workflow every 5 minutes queues a scan when watchlist market rows are older than 10 minutes. Equity refresh is allowed from 09:25 to 16:30 America/New_York on weekdays. |
| Analyze read | Serves the last saved snapshot. Browser reload does not recompute rules. |
| Receipt time | `captured_at` is the worker wall clock, not the session close. |
| Price on the receipt | Worker overwrites tactical price with the last downloaded close. |
| Research jobs | Can recompute the same tactical path at job time, including during the session. |

A historical completed-close replay is therefore a different clock from a hosted-source intraday refresh. This audit did not sample deployed refresh timestamps.

### 1.8 Cash

The hosted Analyze source path has no cash ledger.

- It does not buy, sell, trim, or move cash.
- Portfolio recommendation returns weights, not share quantities or cash balances.
- Uninvested cash yield is not part of the hosted decision.
- Research engines that do keep cash are separate conventions: `backtest_runner` uses one fully funded sleeve and zero cash yield unless a cash proxy is supplied; the November 2026 app-fidelity study used a 25% stock budget, 75% cash, and a lagged-yield primary; several other studies used zero yield or a fully invested account.

A hosted Analyze label cannot be scored as account P&L until cash, unused budget, trim proceeds, and redeployment are specified.

### 1.9 Data trust on the hosted receipt

`decision_contract.build_decision_receipt` copies `data_trust` only if the caller put it on the state. `worker.refresh_market_snapshot` builds the saved receipt without attaching `data_trust.assess_decision_data`. Auto-logged decision rows do attach that assessment, but Analyze reads the saved `rule_outputs` receipt.

`public_contract.decision_payload` treats a missing `executable` flag as true. Methodology copy says blocked decisions should not be executed. On the current hosted snapshot writer, that block is not populated.

Position assessment treats `executable is False` or stale/expired freshness as `refresh_required`. An empty trust object does not trip that check. Receipt age still does.

### 1.10 Streamlit path that hosted Analyze does not run

Streamlit `finalize_rule_action_for_ticker` applies, after `tactical.compute`:

1. Earnings gate: 0–2 days can force `hold_off`; 3–7 days can downgrade Enter/Accumulate to Watch.
2. Quality A/B Avoid-to-Accumulate override.
3. Manual and hidden support levels, including a support-trigger promotion.
4. 30-day remembered trigger memory that can promote Watch/Hold Off to Enter.
5. Final reward/risk gate: Enter with reward/risk < 1.0 becomes Watch.
6. Decision matrix sizing and possible action changes, including quality caps.
7. The same extension overlay used by the worker, applied last.

Hosted-source Analyze can therefore disagree with a Streamlit Analyze view of the same ticker. This audit does not declare either surface “the” historical app, and it does not establish that Streamlit is currently deployed. It records that the mapped Lovable/API source path is the worker receipt, and that Streamlit remains a different finalizer. Deployment parity remains unverified.

## 2. Replay-fidelity contract

A historical replay must name which source path it claims to reproduce. The current hosted Analyze source path and the Streamlit finalizer are different contracts. Deployment of either path was not verified here.

### 2.1 What a hosted-path replay may claim

If, and only if, the replay uses current `tactical.compute` plus `apply_extension_execution_overlay` on completed daily prefixes, with no Streamlit overlays and no present-day quality substitution, it may claim:

- What **current hosted source** would have labeled on those reconstructed bars.
- The setup entry, stop, and targets that source would have written.
- Whether the extension overlay would have capped, downgraded, or staged that label.
- Receipt-contract issues such as missing `entry_size` on an actionable label.

It may claim a paper account result only after naming every execution convention that the hosted source path leaves open.

### 2.2 What a hosted-path replay may not claim

A replay may not claim any of the following without the named missing evidence:

| Claim | Why it is unavailable |
|---|---|
| Literal historical Analyze receipts | Dated hosted receipts, engine versions, and saved settings for 2021–2025 were not supplied to this audit |
| What Streamlit showed | Streamlit finalization is a different path |
| The user’s trades or P&L | Personal fills were excluded |
| Exact app performance | Trim fraction, raised-stop price, starter/normal/full choice, and follow-or-ignore are not unique |
| Next-open fills as deployed behavior | Hosted Analyze source does not fill; it publishes a label |
| Intraday refresh history | Hosted-source worker refreshes are not reconstructed by a completed-close tape |
| Original provider vintages | Current adjusted downloads can revise history |
| Quality-based Accumulate | Hosted path does not apply the A/B override; historical quality tiers were not on the fidelity tape |
| Earnings-gated labels | Hosted worker path does not apply the Streamlit earnings gate |
| Portfolio-sized orders | Public Analyze does not attach portfolio context; personal holdings were not inputs |
| Cash-account identity | Hosted Analyze source has no cash ledger |

Reconstructed receipts with hypothetical as-of timestamps are labels, not proof that a past user saw or executed them.

### 2.3 Required named conventions before any paper P&L

`research_protocol.execution_instruction` already refuses to invent trim fractions or raised-stop prices. A paper study must freeze, in advance:

1. Path: hosted worker overlay, or Streamlit finalizer, or a third research engine.
2. Decision clock: completed close only, or a named intraday rule.
3. Fill clock: next open, same close, or another stated price. Missing opens stay withheld.
4. Size: hosted missing-size behavior, portfolio-cap fractions, or a stated sleeve. Do not silently convert a missing hosted size into full investment.
5. Adds, trims, and trails: explicit fractions and stop prices, or no discretionary management.
6. Exit: saved-stop / structural rule, or another named rule. Advisory “Take profit” is not an automatic sale.
7. Cash: unused budget, trim proceeds, yield, and whether cash is redeployed.
8. Costs, dividends, and corporate actions.
9. Universe and membership, including withheld names.

Until those fields are frozen, a paper result is a convention result.

### 2.4 Existing engines versus the hosted path

| Engine | Signal source | Sizing | Fill / cash | Fidelity to hosted Analyze |
|---|---|---|---|---|
| Hosted Analyze source | Worker compute + extension overlay | Often unset | No execution | This is the mapped hosted source path; deployment unverified |
| Streamlit Analyze | Compute + full finalizer | Matrix sizes | No execution | Different implementation path; deployment unverified |
| `backtest_runner` | Compute + extension overlay | Full equal-capital sleeve | Next open; costs; cash yield optional | Signal path close; sizing and fills are research conventions |
| `validation_backtest` / November fidelity reconstruction | Same hosted signal functions | Study-specific | Study-specific | Can reconstruct current-source labels, not historical receipts |
| `scripts/run_forward_paper.py` | Compute + overlay after 18:00 ET settled close; requires 200 bars | Protocol ledger | Next open; late observations skipped | Closer to a completed-close paper book; still not the hosted Analyze source path |
| Calibration / shadow scores | Saved decision logs | Long or cash; cash earns 0 | 5/14/30-session paths | Directional evidence, not stop-executed or portfolio-sized P&L |

The November 2026 app-fidelity protocol already stated that current source was applied to historical daily bars, that Streamlit finalization was not inserted, that present-day quality was not substituted, and that later paper P&L used a named one-third trim and break-even convention. Those limits still hold. This audit does not re-open that history for rule search.

Saved common-start figures from that study remain convention results on a current-survivor sample: APP_FIXED better/same/worse 120/0/365 of 485, mean account gap −18.34 percentage points versus holding the same 25% budget. They are not literal historical app receipts.

### 2.5 Minimum replay checklist

A later hosted-path replay is faithful only if all of the following are true:

- Source hashes match the hosted functions under test.
- Histories are prefixes as of the decision session; future bars are unused.
- Relative strength keeps the deployed positional calculation unless a separately named repair is under test.
- MA200 fallback before 200 bars is preserved.
- Streamlit earnings, quality, matrix, manual levels, and trigger memory stay off unless the claim is Streamlit fidelity.
- Missing `entry_size` stays missing; it is not rewritten as full size.
- Discretionary trims and stop raises stay unspecified unless a named convention supplies numbers.
- No receipt, fill, or price is invented to complete a path.
- The report states what it cannot claim, using the table in section 2.2.

## 3. Findings

1. Hosted Analyze is a saved-receipt reader. The worker writes `tactical.compute` plus the extension overlay. Streamlit finalization is a different engine surface.
2. Hosted actions are Enter, Watch, Hold Off, Avoid, and overlay-only Accumulate. Quality-based Accumulate is Streamlit-only.
3. Hosted ordinary Enter often has no `entry_size`. Analyze can show a blank size. Portfolio math, when used, treats that blank as a starter.
4. Public Analyze does not emit hold, trim, or sell. Those labels are private, advisory, and incomplete: trim fractions and raised-stop prices are unspecified.
5. Avoid is not a sell. A full-exit read requires a broken saved stop, or Avoid with price below both MA50 and MA200.
6. The hosted Analyze source path does not execute and has no cash account. Account P&L needs a named convention. Deployment of that path was not re-verified.
7. Hosted decisions can use an unfinished daily bar during market hours. Completed-close replays do not reproduce that clock.
8. Hosted snapshot receipts currently omit `data_trust`, and the public contract treats missing `executable` as true.
9. Hosted assessment does not receive Streamlit’s `event_risk_days`, so the earnings review branch is not on the mapped worker receipt.
10. A historical replay can reconstruct current hosted-source labels. It cannot claim historical receipts, user trades, exact discretionary P&L, or deployed intraday refresh history.

## 4. Remaining technical blockers

These block a stronger fidelity or P&L claim. They are engineering limits, not requests to change hosted-source rules in this pull request.

1. **No dated historical hosted receipts** for the replay window, so reconstructed labels cannot be checked against what Analyze stored at the time.
2. **Discretionary management is not a unique policy.** Trim 1/3–1/2, “some” profit, trail, and raised-stop prices remain unspecified.
3. **Hosted `entry_size` is often absent** on actionable labels. Portfolio default-to-starter is a hidden convention, not a displayed Analyze size.
4. **Two implementation/finalization paths exist; only the hosted source path is mapped here, and deployment parity remains unverified.** Hosted worker receipts and Streamlit Analyze can disagree on earnings, quality Accumulate, matrix size, trigger memory, and reward/risk downgrades. This audit did not establish that the Streamlit path is currently deployed.
5. **Hosted receipts omit data-trust fields** that methodology and attention logic expect.
6. **Deployed website/backend parity was not re-verified** in this audit.
7. **Personal settings and holdings** needed for portfolio size and position reads were not available, and must not be guessed.
8. **Original provider vintages and a survivorship-complete security master** remain unavailable for any stronger historical claim.

No production recommendation change is proposed here. Tuning is out of scope until a named path, clock, size, and execution convention are frozen.

## 5. Out of scope

- January fresh-account reconciliation, QQQ validation, and pull requests 35, 36, and frontend 30.
- New strategies, threshold changes, or inspected-history searches.
- Production publication or trading.
- Paid model calls.
