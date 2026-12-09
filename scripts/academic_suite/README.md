# Academic stock portfolios v1

Run from the backend checkout with pandas, numpy, openpyxl, certifi installed:
`python scripts/fetch_academic_data.py`, then `python scripts/academic_suite/run.py`.
The downloader writes primary source archives to the shared project outputs directory. It records hashes; the runner rejects changed bytes. Retain archives alongside the immutable output artifact; later source vintages must be new studies, never relabel this one.

Primary specification was fixed before calculating the five common-history outcomes. Additional longer-history display windows were added after inspecting the common period; no portfolio parameters were changed. Results end December 2025. All portfolios are long-only value-weighted characteristic sorts; not paper long/short-factor returns, live holdings or ETF proxies. Source annual tables independently check compounded French monthly returns (rounding differences <0.05 percentage point). AQR quality uses its own RF worksheet to convert excess returns to total returns. Monthly risk underestimates intramonth losses.

Actual SPY uses month-end adjusted closes from the existing archived Yahoo source (daily since Jan 1993); full calendar-year comparisons start 1994. Earlier US-market returns are French Mkt-RF plus RF, explicitly not SPY. No fees/taxes or paid services. No strategy activated.

Momentum is the strongest return candidate across the long/common and SPY eras, but publication histories alone do not establish retail implementability. Next implementation gate: point-in-time constituents, exact rebalance/execution, survivorship/delisting checks and source-stock capacity. This release closes the author-history research comparison, not that unavailable implementation proof. Buffett's Alpha is source-audited but not falsely claimed replicated.
