# Market Outlook / daily email migration

## Contract

The worker owns `market_regime_daily`. `/v1/regime`, Lovable's Market Outlook page and the email consume the same saved snapshot. Email never fetches Google Apps Script or independently computes a market call. Snapshot IDs and engine versions identify the exact read. The app's current canonical rules remain authoritative; the old Google score (for example 1.06) and the app's integer opportunity score are different models and must not be presented as interchangeable.

Source fixes in this release: November ISM uses “lower than,” which the old parser missed; missing macro inputs are UNKNOWN rather than CLEAR; equity and macro observations retain their original dates; source validation is separate from generated time. Daily prose is deterministic from the snapshot, avoiding invented index names or additional AI charges. Alternative.me sentiment is explicitly a crypto proxy.

## Morning email

Weekdays, target 9:20 ET. GitHub checks both DST UTC offsets and retries through a bounded 10:30 ET window; GitHub cron delivery is approximate, not an exact-minute SLA. Refresh completes synchronously before validation and queuing. Required equity inputs must include the latest completed U.S. session; after 10 ET on a trading day they must include today's observations. Required monthly inputs have a 75-day maximum observation age; daily credit/curve inputs 10 days. Missing/stale inputs withhold the briefing. These are operational freshness limits, not economic release-calendar certification.

The current email preserves the original detailed briefing sections using Trading Desk's branding. It leads with the canonical action, stance, near-term timing, engine reason and change since the previous snapshot. The first three saved stories lead Market Intelligence; additional stories retain their detailed analysis below. Observation dates distinguish price history from monthly economic observation periods, without presenting download timestamps as release dates. Partial calendar coverage and unavailable research receive short reader-facing notes. Internal engine/version diagnostics remain in operational records rather than the customer footer.

One stable recipient/day key deduplicates refreshes, versions and reruns. The frozen HTML/text body is persisted once. Provider retries use the outbox UUID as a Resend Idempotency-Key (24-hour retention); retryable rows are limited to 23 hours. Morning messages expire at 10:30 ET. Interrupted sends may be retried with that same key. A current opt-out or changed delivery address prevents claiming an old queued message.

## Deployment / activation

1. Deploy this code and run **Daily Market Outlook briefing → refresh**. Verify `/v1/regime` schema 5, required observation dates, data trust and snapshot ID in Lovable.
2. Use Resend with an owned, verified sending subdomain. No new paid plan is required by this implementation; do not purchase one automatically.
3. Configure encrypted GitHub Actions secrets `RESEND_API_KEY`, `NOTIFICATION_FROM_EMAIL`, `UNSUBSCRIBE_SECRET`, and `NOTIFICATIONS_ENABLED=true`. The API host must use the same `UNSUBSCRIBE_SECRET`; do not expose it to the browser. Existing `DATABASE_URL` stays server-side.
4. Set the repository variable `MARKET_BRIEFING_ENABLED=true` only as part of cutover. Until enabled the scheduled job is skipped. Explicit manual refresh does not require email credentials. Test/enroll modes require the configured sender and enable flag, but no subscriber exists until enrollment.
5. Run manual workflow **test** with the existing verified app email. This does not enroll the address or consume the daily scheduled-send key. Verify both provider acceptance and inbox receipt. Explicit test keys include the snapshot ID: a retry of the same snapshot deduplicates, while a newly refreshed, explicitly requested test can send a revised preview. The normal recipient/day key remains unchanged.
6. Verify `/email-preferences?token=...` and the signed POST opt-out work; GET alone does not unsubscribe. Re-enroll only with the user's authorization.
7. Reversibly disable the legacy Google email path (preserve code, triggers and archived scans; do not permanently delete). Enroll the verified app email via manual **enroll** mode. Check the first new morning briefing and record its provider/inbox receipt.
8. If cutover fails, disable the repository variable, cancel pending outbox rows and restore the legacy email guard. Do not run both daily senders in parallel.

The legacy script must remain active until step 5 succeeds. A successful local render or provider adapter unit test is not a delivery receipt.

## Commands

- Preview without sending: `python send_market_briefing.py --snapshot /path/snapshot.json --preview /path/preview.html`
- Refresh app without sending: `python send_market_briefing.py --refresh-only`
- Test only to an existing verified account: `python send_market_briefing.py --test-recipient ADDRESS`
- Authorized migration enrollment: `python send_market_briefing.py --enroll ADDRESS`
- Scheduled production run: `python send_market_briefing.py`

## Original Google Script template and shared daily research

The active renderer derives from Google Script buildEmailHTML, with the actual Trading Desk wordmark and navy/blue palette. The Call now leads, followed by the Morning Briefing 2x2 grid, Today's Market with Today's Context and Forward Watch, Market Intelligence and calendar, Market Scenarios & Signals, published framework gauges, compact Crypto verdicts, observation dates, Market Outlook link and unsubscribe. The separate expanded-table design is removed. SPY stays labelled SPY; it is not renamed SPX.

The Google script had its own callClaudeDailyContext research object; the earlier worker did not migrate that generator. The worker now ports that daily research into a durable market_briefing_editorial cache and embeds it in the canonical snapshot. The same existing Haiku model and app API connection are used, bounded to three searches and one claim per ET day; no automatic paid retries or Sonnet escalation. This restores existing daily-email behavior, separate from historical strategy testing. Stories require URLs present in actual provider search/citation metadata. Engine decisions and watch triggers remain canonical. Both API news and template read the same saved story fields, including what happened/changed, tone, reported reaction, implications and monitoring. The source-backed official calendar remains independent of model-generated dates.

The date-scoped operator-reviewed migration record is verification evidence for that date only. It is not reused on later dates and does not prove future automated research succeeds. First regular in-window weekday delivery and subsequent automated source validation remain operational verification items until actual receipts establish success.

## Research failure diagnosis and free replay

Parser `research-parser-v4` distinguishes incomplete provider turns (`pause_turn`, `max_tokens`, refusal/client tool use), search-tool errors, missing search evidence, invalid JSON and rejected source/date evidence. Introductory braces and JSON strings split across citation-bearing text blocks are handled without repairing truncated payloads or accepting uncited URLs. These are reproduced parser defects, not proof of the cause of an earlier response that was not retained.

Future provider responses retain only research content/citation metadata in the private `market_briefing_research_evidence` table (one row per day, 256 KiB bound). Opaque encrypted tool data and request metadata are excluded. This table is not part of the public market contract. Failed daily results may be re-parsed after a parser release, without another provider request. The generation version and daily claim are unchanged: deploying this repair does not reset the day's paid budget. Older failures without a saved response report `legacy_response_not_retained`; they cannot be retrospectively diagnosed or declared repaired.

Each refresh/test/scheduled run writes a safe verification receipt and GitHub job summary distinguishing delivery status from complete editorial content. A successful degraded send is not counted as successful detailed research. The first normal weekday morning delivery and an actual validated automated research result remain required before the migration is fully verified.

Provider response semantics: https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool and https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons . No automatic paid continuation was added.

## GitHub-only morning scheduling

The owner chose to keep GitHub Actions; no paid Render cron service is provisioned.
Primary cron requests begin at **04:17 Eastern**, checking both UTC offsets for DST.
An existing scheduled-worker completion can also supply an early runner. The
runner admits starts from 04:00 onward and remains active instead of discarding
the early run. An additional 08:53 start and the existing backups remain.
It waits until **09:10** to prepare the canonical snapshot/research, then waits until
**09:20** before invoking the normal validated sender. Backup starts at :13, :23
and :43 in the configured UTC hours handle delayed runs. Python gates weekdays,
the unused offset, and the 10:30 AM Eastern deadline. The workflow timeout is 360
minutes, within GitHub’s six-hour hosted-job limit, so a 04:00 start can wait
until 09:20 and complete preparation/delivery without timing out.

A fresh prepared snapshot is validated and reused; missing or stale inputs trigger
a synchronous refresh before delivery. Existing provider day claims and recipient/day
delivery keys remain unchanged. An early job cannot send before 09:20. A delayed
job inside the morning window sends when it runs; an expired job sends nothing.
GitHub can still delay or drop scheduled runs, so this mitigation improves the buffer
but is not a precise-time delivery guarantee. Normal scheduled inbox delivery still
requires observation; a manual dry check is not proof of scheduler reliability.

The research request now starts from dated, trusted publisher RSS discovery candidates
and enforces the trusted domains in the provider tool configuration. Feed hints do not
bypass provider-citation/source/date checks. No consensus, reaction or narrative details
are filled in when unverified. The existing single daily call, model, search and token
budgets remain unchanged. Overnight refreshes no longer consume the morning research
claim before 09:10 ET. Existing failed day claims are not reset, so today's empty result
cannot be presented as repaired by this release. The next normal daily call must establish
live success; free fixtures establish behavior, not editorial quality.

The morning workflow also listens for completion of scheduled **Trading Desk worker**
runs on `main`. This is a second launch path if its own cron is missed. Worker
maintenance can fail after a successful market refresh, so the completion's success
status is not used as proof of data quality: the normal snapshot audit still gates
sending. Only scheduled main-branch worker runs qualify. Automatic runs outside the
morning window skip before dependency installation. Manual modes remain explicit.
This remains GitHub-only, so a complete absence of morning GitHub activity can still
prevent delivery; the backup is not an independent hosting scheduler.


## Explicit delayed recovery

The `catchup` operator mode is separate from automatic scheduling. It refreshes
and audits current market observations, reuses any saved research without passing
model credentials to generation, labels subject/body as delayed and uses the
same recipient/day key as the normal briefing. A catch-up can only be started on
a weekday from 09:20 through 16:29 Eastern. Its queued message expires after 15
minutes or at 16:30, whichever comes first. Canonical data/trust checks remain
unchanged. Automatic runs still stop sending at 10:30; they never use this mode.
Existing expired day keys are not overwritten or reset. A green skipped workflow
is explicitly labelled “No email sent” in its summary, not delivery success.
