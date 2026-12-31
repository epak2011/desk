# Canonical alert freshness (`session-alerts-v1`)

API alerts and the daily digest both use `canonical_alerts.py`, which reads `rule_outputs` and `market_snapshots`.

## Policy

- Timestamps must be present, parseable, timezone-aware, and not in the future.
- Crypto (`-USD`, `-USDT`) is current for 60 minutes.
- During an NYSE session, equities are current for 30 minutes.
- Outside a session, equities are current when observed no earlier than 30 minutes before the latest NYSE close. `exchange-calendars` supplies holidays and early closes.
- `decision_receipt.captured_at` and the provenance of the receipt's source prices must both be current. If a market snapshot supplies the price, that snapshot's own provenance must be current as well.
- Explicit data-trust failures still veto price alerts.

## Source bar provenance

The worker downloads daily bars, which carry only a session date. It stores that date unchanged in `source_bar.date` on both the market snapshot and the served receipt, and stores the download time separately in `source_bar.retrieved_at`. A missing bar label stays empty. The date is kept out of `input_snapshot.source_as_of` so the app does not display it as an exact time.

- `retrieved_at` must pass the age rules above.
- An equity bar must come from the NYSE session in progress, or from the latest completed session when the market is closed.
- A crypto bar must come from the UTC day on which it was retrieved.
- An exact, timezone-aware `input_snapshot.source_as_of` is accepted for a receipt that has no `source_bar`. When a receipt has both, both must be current.
- `retrieved_at` is recorded as soon as the download returns.

## Execution blocking

When the worker builds a receipt, it applies the same session check to the ticker's bar and to the SPY bar, stored separately as `decision_receipt.benchmark_source_bar`. The SPY bar always follows the NYSE calendar, including for crypto. If either bar is stale or undated, the receipt gets `data_trust.status = "blocked"` and `executable = false`, and the worker does not add that decision to the calibration log. Alerts recheck the SPY bar when they are built.

This check runs when the receipt is created. A receipt that was current then keeps its stored trust value as it ages, while alerts and the read-time freshness label continue to age it.

## Scheduled runs

The scheduled worker (`--maintenance --drain`) builds and sends digests after it has processed that run's jobs, including the watchlist market scan. On weekends and evenings the worker runs hourly, so a digest built before the scan could find crypto prices just past the 60-minute limit and lock in an incomplete digest for the day.

## Rows that need fresh collection

Rows saved before this change have no `source_bar`. Their `updated_at` is not trusted because `backend_layer.read_json_table_many` fills a missing value with the storage time. These rows raise no price alerts until the scheduled market refresh or a user refresh collects them again. No timestamps are backfilled and no research jobs are queued.

`canonical_alerts.needs_collection` lists the affected tickers and missing fields. The digest run returns that list and logs the tickers. Production rows were not inspected.
