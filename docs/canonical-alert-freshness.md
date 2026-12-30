# Canonical alert freshness (`session-alerts-v1`)

API alerts and the daily digest both use `canonical_alerts.py`, which reads `rule_outputs` and `market_snapshots`.

## Policy

- Timestamps must be present, parseable, timezone-aware, and not in the future.
- Crypto (`-USD`, `-USDT`) is current for 60 minutes.
- During an NYSE session, equities are current for 30 minutes.
- Outside a session, equities are current when observed no earlier than 30 minutes before the latest NYSE close. `exchange-calendars` supplies holidays and early closes.
- `decision_receipt.captured_at` and `decision_receipt.input_snapshot.source_as_of` must both be current. If a market snapshot supplies the price, `market_snapshots.observed_at` must be current as well.
- Explicit data-trust failures still veto price alerts.

## Source observation time

The worker records the time it retrieved the daily bars as `observed_at` on the market snapshot and as `input_snapshot.source_as_of` on the served receipt. This is the retrieval time of the bars. It does not prove that the provider's latest bar is from the current session.

## Rows that need fresh collection

Rows saved before this change have no `source_as_of` or `observed_at`. Their `updated_at` is not trusted because `backend_layer.read_json_table_many` fills a missing value with the storage time. These rows raise no price alerts until the scheduled market refresh or a user refresh collects them again. No timestamps are backfilled and no research jobs are queued.

`canonical_alerts.needs_collection` lists the affected tickers and missing fields. The digest run returns that list and logs the tickers. Production rows were not inspected.
