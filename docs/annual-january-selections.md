# Annual January selection publication

Protocol: `january-ltm-total-return-v1`. This publishes research lists only. It does not execute trades, send email, call models, or extend archived performance curves.

- Rank a complete prior calendar year's adjusted total return between the final NYSE closes of the two preceding Decembers. Exclude returns of 200% or more; exclude verified incomplete-year IPO histories. Resolve ties by ticker.
- Require a dated year-end State Street SPY equity-holdings file and an exact cross-check against the current Wikipedia S&P 500 constituent table. SPY is a membership proxy, explicitly disclosed. No undated or stale fallback is accepted.
- Capture membership immutably before the daily official file rolls forward. Store its date, URL, download hash and collection timestamp. Missing or mismatched membership blocks publication.
- Require exact baseline and formation adjusted closes for every remaining constituent. Missing observations block publication rather than silently reducing the universe. Retain each stock's two endpoint observations and exclusion reason.
- Publish no earlier than two hours after the final December exchange close. The next January's first exchange session is a planned comparison entry date, not an execution receipt.
- `strategy_annual_universes` and `strategy_annual_selections` are protocol/year keyed, transactional, first-write-wins tables. Retries cannot silently replace a verified list. A correction needs a new reviewed protocol/version.
- GitHub Actions runs around December 30–31 and January 1–14, with manual dispatch for recovery. Free-source availability and scheduler delays can defer publication; the UI shows pending, never guessed picks.
- Public `GET /v1/strategies/january-selection` reads saved state only. It never starts downloads or generation. Its January 1–14 America/New_York relevance flag controls the app-wide notice. Outside the window the annual panel remains available in January winners.
- The annual publisher does **not** refresh the frozen 2001–2025 comparison, its separate 2026 partial-year ledger, or the ETF simulator. Their source-specific date boundaries remain visible.

For January 2027 the formation close is December 31, 2026 and the planned first January close is January 4, 2027. A pre-year-end dispatch must succeed as `scheduled`, without creating picks or querying price sources.
