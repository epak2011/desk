# January research evidence supplement for Grok

Added December 24, 2026. These files were local research outputs omitted from the initial handoff. This branch adds evidence only; it changes no production calculation, API response or strategy.

## Files requested
- `saved_studies/january-baskets-2000s/daily-top{1,3,5}-2000-2025-close.csv.gz`: saved ongoing account paths (`date,value,spy_value`). These are evidence for the old continuing-account interpretation, not fresh cash invested in each selected start year.
- Fresh 2020–2025 paths: `saved_studies/january-baskets-longer/daily-top1-2020-2025-close.csv.gz`, the equivalent Top 5 file, and `saved_studies/january-top-three/daily-2020-2025.csv.gz` for Top 3. Inspect the paired protocols/results before comparing numbers.
- `supplemental_provider/SPY.csv` and `QQQ.csv`: saved free provider snapshots from the published ETF study. These are NOT certified as the exact January-study data vintage. They can support a separately versioned benchmark reconstruction, subject to adjustments/distribution and execution checks. Do not silently substitute their results for the study's embedded `spy_value`.
- Available annual fresh paths, component-value ledgers, event journals, selections, results and verification files are included. Components are marked values, not a complete purchase-lot/quantity ledger. Do not claim quantities/fills can be fully reconciled from value columns alone.
- `replay_source/`: local source that generated the reconstructed studies. Scripts expect additional workspace inputs and are not standalone here. Raw licensed CRSP observations and the full constituent price/membership store are intentionally NOT published.

## Scope and remaining gaps
The January study's exact matching standalone QQQ file has not been established. There is no newly validated fresh QQQ ending in this supplement. Some older histories used close fills because opening quotes were unavailable; mergers and warrant proxies require the existing study's qualifications. Read all available protocol and verification documents.

A saved continuous curve cannot in general be rescaled to represent a fresh start: fresh account purchases, cash and corporate actions must follow the specified start-date contract. Use the saved fresh-start paths as controls, not proof of a complete corrected implementation. If more raw inputs are necessary, identify the exact missing columns/dates and propose a lawful retrieval path rather than fabricate prices.

This supplement unblocks inspection of the previously missing evidence. It does not establish that all data required for a complete independent replay are now in the repository. The separate Analyze decision-engine audit remains distinct from this January Strategy Lab task.

`manifest.json` records each original workspace path and SHA-256. This is simulated research data, not personal holdings or trades. No email records, environment files, credentials or private provider AI responses are included.
