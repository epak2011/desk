# Refreshing saved Strategy Lab ETF research

The customer page and browser reloads read saved comparisons; they do not download prices.
Run `python scripts/strategy_coverage/refresh_funds.py` from the backend directory to capture free actual ETF history through the last completed NYSE session. It refuses incomplete histories, archives sources by digest, stages and validates both updated artifacts, and replays the existing ETF allocations without tuning parameters. Actual fund prices retain embedded expenses and distributions. No model calls are used.

This updates the interactive ETF price cache and the ETF/published-adaptation YTD groups only. Completed-year studies, monthly author portfolios, stock membership archives, corporate-event treatment and January selections remain frozen at their own documented cutoffs.

After validation, deploy the backend artifacts. In the frontend, run `python scripts/export_research_snapshots.py --backend /path/to/backend` to regenerate exact backend responses and the shared date constraint. Build/test and publish that frontend release. The header, input maximum and default end date then use the same generated cutoff. Refreshing a browser cannot publish a new research snapshot.

The original `fetch.py`/`build.py` are the dated December 14 reconstruction, retained for reproducibility. Use `refresh_funds.py` for subsequent ETF-only updates.
