# Bounded outcome maintenance

The former scheduled scorer downloaded every decision document. The audited
archive contained 28,185 records and 161,435,044 JSON bytes, so the 32 MB history
transfer guard correctly stopped it. The guard is unchanged.

The replacement reads a small full-history index (IDs, dates, ticker, action and
rule-source flags), then uses `engine_evaluation.independent_cohorts` unchanged.
It reads report-only fields for every selected cohort, with an explicit recorded-
input presence marker rather than the full frozen snapshot. Historical date,
family, tie-breaking, versions, outcomes, shadow results and report population
are retained. Total logged and excluded non-rule counts come from the full index.
Invalid dates retain their original exclusion behavior. There is no recent-date
cutoff, sample, top-N evidence limit or reinterpretation of old trading calls.

At most 12 due scores and 12 shadow-backfill candidates are hydrated as original
records per pass (24 distinct rows maximum). Shadow-backfill version markers
advance durably even if no new candidate applies. Original frozen inputs are used
for backfill; absent inputs are not reconstructed. Writes merge only outcome,
shadow evaluations and backfill-version fields, preserving source signals,
frozen inputs, timestamps, prices and unrelated/private fields.

All history-bearing reads are sized server-side before transfer. They use the
existing shared 1 GB rolling 30-day ledger and remain within a cumulative 32 MB
maintenance-run allowance, including reservation headroom. A statement has a
60-second timeout. Missing/cohort-ID-inconsistent details or a budget failure
withhold the new publication; they never silently truncate the population.
There is no full-history fallback and no allowance reset or increase.

The successful-publication gate remains 20 hours and the durable attempt gate
remains six hours. A publication with per-ticker scoring errors is labelled
`partial_error` and cannot masquerade as a successful twenty-hour checkpoint;
the six-hour retry gate still applies. A completed batch is labelled
`batch_complete`, with remaining score/backfill counts explicit. Batch success
does not mean every historical path has finished updating.

Verification includes full-original versus compact-cohort equality for every
published evidence field over a varied fixture history, plus live database SQL
projection parity on a bounded original-record sample. The operator commands
`python send_market_briefing.py --audit-outcomes` and `--score-outcomes` make no
Claude calls and send no emails. The audit reserves normal read allowance but
never writes decisions or publishes a scoring result.

For this migration only, `--recover-outcomes-once` can verify one batch after a
legacy full-read failure has taken the normal cooldown slot. It inserts the fixed
`bounded_outcome_recovery_v1` claim with `ON CONFLICT DO NOTHING`; reruns cannot
reuse it. It does not alter the normal attempt row, any AI claim or a successful
publication. The same bounded reader and history allowance apply. This is an
explicit operator workflow mode, never an automatic schedule mode. A skipped
normal run or a used recovery claim is not reported as scoring success.
