# Strategy Lab refresh and fresh January ledger

`Refresh Strategy Lab research` runs after close and overnight using free Yahoo Finance adjusted closes. NYSE holidays and early closes are calendar-aware; normal scheduling waits two hours after close. Manual dispatch can request an already-closed session. No models, email or orders are called.

Two studies publish independently only after validation. Compressed, checksum-verified evidence is versioned in `strategy_research_versions`, with a monotonic latest pointer and small separate attempt records. A failed update retains the last verified snapshot. The public `data-status` route exposes actual cutoffs and safe success/blocked status; read endpoints never collect data. These tables use the existing server DATABASE_URL and are provisioned transactionally by the scheduled writer.

## Funds

The complete 2011-to-latest SPY/QQQ/SPXL/TQQQ matrix requires every matched NYSE close. `/funds/compare-current` uses the refreshed data; frozen legacy comparison endpoints remain reproducible. Actual fund expenses and financing are embedded in prices and are not subtracted twice. Completed years require the actual final exchange session, replacing the former December 28 heuristic.

## January account

The refreshed account begins with $10,000 at the first January 2026 close, using the checksum-verified recorded 2026 picks. Each later year requires a validated annual publication available by its planned first-January entry close. Top 1/3/5 rebalance then; SPY/QQQ buy once and hold. All five have identical dates/capital, no deposits and zero added costs/cash yield.

Holdings are **adjusted-total-return units**, not broker share counts or live executions. Each trade reconciles units × adjusted price and cash before/after. Every daily account reconciles holdings plus cash to the chart value. Dividends and splits remain embedded. The full daily ledger is explicitly downloadable; the normal response sends terminal holdings and transaction records only.

WBD was acquired for $31.01666668 per share on October 6, 2026. The SEC closing announcement confirms cessation of trading. Only its held-interval archive observations are included in the corporate-action seed, extracted from the exact checksum-verified original January source parquet. All those WBD adjusted and nominal closes are equal, validating conversion to nominal-share cash. Its proceeds are credited as a cash entitlement on the effective date and held at zero yield until rebalance; they are never forward-filled as stock prices or invested in a guessed successor. Unknown future delistings or missing held prices block the affected snapshot until independently verified.

Sources: https://www.sec.gov/Archives/edgar/data/2041610/000110465926113913/tm2626659d7_ex99-1.htm and the archived source hash in `january-corporate-actions-v1.json`.

The old 2001–2025 continuing-account comparison and the archived partial 2026 snapshot remain separate. No splice, rebasing or extrapolation extends them. Fresh January starts can be selected by entry year, and end dates can be any verified close interval. Partial-year statistics stay separate from completed-year means/medians and win counts.

## Overlap check

The new replay was also compared against the independent frozen January study through November 23, 2026. The maximum ending-balance difference was $1.72 per $10,000. The archived and freshly downloaded adjusted-price fields differ (including the NEM and benchmark adjustment factors); the current source revision is therefore recorded separately. No old points were rescaled to make the two vintages appear identical.

New research and annual-publication tables enable row-level security with no public write policies. Only the server database role publishes them; public HTTP routes return validated research fields.
