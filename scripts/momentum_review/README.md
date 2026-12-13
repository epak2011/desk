# Momentum benchmark review v1

Research-only fixed variations. Protocol saved before variant outcomes; no parameter optimization. Top 1/Top 5 were added as previously published reference controls after inspecting the initial Top 3 shortlist; they do not alter momentum rules.

Run `python scripts/momentum_review/run.py` from the backend with the existing free primary-source archives and archived daily prices in the shared project `outputs` directories. It also builds the separate `academic-stock-v2` artifact. V1 evidence and endpoints are preserved. Source hashes, prior-month trend decisions, monthly returns and year-by-year comparisons are retained. Never relabel revised source vintages as the same saved study.

Comparison of strategies uses 2011–2025, from preceding December month-end through final December close, to include actual TQQQ and SPXL. Longer 2001–2025 includes only portfolios with full histories; no synthetic leveraged returns. January accounts are the previously released continuing-account portfolios (cash/corporate-action assumptions unchanged), rescaled to equal capital. Price-provider histories remain conditional research inputs, not vendor-certified point-in-time holdings.

Primary metrics: complete-calendar-year wins versus SPY, QQQ and both in the same year. Also show CAGR, mean/median annual returns, month-end drawdown and daily drawdown where available. Fees/taxes zero; actual fund expenses already embedded. Research portfolios provide monthly returns only; their drawdowns are not comparable to daily drawdowns. Fixed 2000–2012 / 2013–2025 chronological split is not an untouched holdout. Paired win-indicator diagnostics use exact binomial discordant-year counts and within-window Holm correction across eight tests; serial independence is an assumption, so the diagnostic is not a guarantee.

Finding: quality blending improves SPY year wins but not QQQ; broadening improves QQQ wins but reduces compound return. No fixed tweak established robust improvement across both benchmarks. January Top 3 and leveraged ETFs remain strong historical candidates with materially different risks. No strategy activated and no production decision rules changed.
