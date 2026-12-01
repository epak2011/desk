# Index entry research — 2026-12-01

Read-only research artifacts; no production signals or trading policy changes.

From the backend repository root, with a research Python environment containing numpy, pandas, yfinance, xlrd and certifi:

```sh
python scripts/research/fetch_pullback.py
python scripts/research/build_pullback.py
python scripts/research/fetch_valuation.py
python scripts/research/build_valuation.py
python -m unittest discover -s scripts/research -p 'test_*.py'
python -m unittest tests.test_new_index_research
```

The pullback runner writes `outputs/index-pullback-study/` including its protocol, source hashes, 49,140-account ledger and summaries. The served gzip is the same JSON, compressed with mtime=0; its separate manifest hashes the compressed bytes. The valuation runner writes its frozen protocol, source hashes, per-year coefficients/decisions, forward outcomes and summary, then bundles the served gzip and digest. Source downloads can revise over time; compare hashes before claiming reproduction of the saved release. Do not overwrite a saved protocol or relabel a new study version.

Pullback: actual SPY/QQQ prices through 2025, monthly cash availability April 2000 onward, completed 1/3/5-year horizons, all ten 5–50% thresholds. Primary high is trailing 252 sessions; 63 sessions and since-inception highs are sensitivities. Prior-close signal fills next open. The immediate account buys at start open. Both hold to a common end close; never-buy cases remain cash. Total-return adjustment retains distributions and actual fund expenses. Zero extra costs/taxes; 3% waiting-cash sensitivity is hypothetical. Overlapping starting cohorts are not independent observations or stocks.

Valuation: inspired by Damodaran Session 33, not a rule proposed verbatim in the slide. E/P is regressed on bond yield and bond-minus-bill spread on years strictly before each signal, with at least 20 observations. Positive residual selects next calendar year's S&P 500 total return; otherwise zero-yield cash. Controls and sensitivities were fixed before outcomes. 45 annual outcomes, 1981–2025. The source earnings footnote explicitly preserves year-end estimates, but independent vintages are unverified. This is an annual academic index proxy, not exact ETF execution. Never apply the screenshot's full-sample coefficients retrospectively. No untouched holdout; results do not establish statistical significance or a current buy recommendation.

Free source workbooks: https://pages.stern.nyu.edu/~adamodar/pc/datasets/histimpl.xls and https://pages.stern.nyu.edu/~adamodar/pc/datasets/histretSP.xls. Price data fetched from Yahoo Finance through yfinance. Runtime consumes only saved artifacts and does not download data or call paid models.

Source replication check: current workbook over 1960–2024 gives coefficients approximately 0.03510, 0.53435, −0.09517 and R² 41.45%; the supplied slide shows 0.0341, 0.5618, −0.1161 and 47.4%. The source vintage/definition discrepancy is unresolved and prominently disclosed. This test is an adaptation of the idea on the downloaded data, not exact slide replication.
