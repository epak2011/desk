# Analyze entry-only historical validation results

Over 63 sessions, waiting for an entry label did better for **57 of 496 stocks (11.5%)**, the same for 0 (0.0%), and worse for 439 (88.5%). The median stock gap was **-1.52 percentage points**. Over 252 sessions, waiting for an entry label did better for **42 of 495 stocks (8.5%)**, the same for 0 (0.0%), and worse for 453 (91.5%). The median stock gap was **-2.29 percentage points**.

Most stocks lagged the immediate purchase in every origin year with mature windows, at both horizons. This is a reconstruction using the current Analyze source on a new Yahoo download from December 27, 2026. It is **not an exact replication** of the archived November 2026 data and does not represent recorded historical recommendations or personal trades. Research only; no production changes.

## Scope and method

The fixed protocol is [analyze-historical-validation-v1.md](analyze-historical-validation-v1.md). The cohort contains all 504 equity lines from the archived November 4, 2026 IVV S&P 500 proxy. Of these, 497 had valid downloaded histories and 496 contributed at least one scored window. This is a current-survivor sample, not historical index membership.

Each independent account starts with $10,000, entirely allocated to one stock sleeve. The immediate control buys at the first trading session's open of each month. The rules account buys the whole sleeve at the next open after the first Enter, Enter Now, or Accumulate label, following the literal fixed protocol without an additional invalidation gate. Both accounts then hold to the same endpoint. If no label occurs, the rules account remains cash and is included. Signals use the preceding completed close and the two calendar years through that close, with original positional relative strength and unaccelerated level detection.

Cash yield, commissions, slippage, and taxes are zero. Splits change share quantities; dividends are credited as cash on the ex-date to previously held shares. Endpoints are closing valuations, not sales.

For each stock, year, and horizon, monthly paired return gaps are averaged equally. The combined result averages each stock's available years equally and classifies that stock once. A gap within ±0.01 percentage points is the same. All returns are cumulative, not annualized.

## Stock outcomes

Gap = rules return minus immediate-purchase return, in percentage points.

| Sessions | Origin year | Stocks | Better / same / worse | Mean gap | Median gap | 5th / 95th percentile | Scored / requested windows |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 63 | 2021-2025 | 496 | 57 (11.5%) / 0 (0.0%) / 439 (88.5%) | -1.53 | -1.52 | -3.66 / 0.75 | 28,484/29,232 |
| 63 | 2021 | 489 | 70 (14.3%) / 1 (0.2%) / 418 (85.5%) | -1.69 | -2.02 | -4.76 / 1.94 | 5,838/6,048 |
| 63 | 2022 | 490 | 165 (33.7%) / 2 (0.4%) / 323 (65.9%) | -0.31 | -1.05 | -4.63 / 6.20 | 5,877/6,048 |
| 63 | 2023 | 491 | 83 (16.9%) / 0 (0.0%) / 408 (83.1%) | -2.57 | -2.46 | -7.25 / 2.24 | 5,890/6,048 |
| 63 | 2024 | 495 | 94 (19.0%) / 0 (0.0%) / 401 (81.0%) | -1.34 | -1.59 | -4.89 / 2.70 | 5,923/6,048 |
| 63 | 2025 | 496 | 126 (25.4%) / 1 (0.2%) / 369 (74.4%) | -1.54 | -1.71 | -6.70 / 4.63 | 4,956/5,040 |
| 252 | 2021-2025 | 495 | 42 (8.5%) / 0 (0.0%) / 453 (91.5%) | -2.33 | -2.29 | -5.32 / 1.20 | 23,528/24,192 |
| 252 | 2021 | 489 | 70 (14.3%) / 1 (0.2%) / 418 (85.5%) | -1.68 | -2.07 | -5.61 / 3.30 | 5,838/6,048 |
| 252 | 2022 | 490 | 117 (23.9%) / 4 (0.8%) / 369 (75.3%) | -1.08 | -1.60 | -6.33 / 6.19 | 5,877/6,048 |
| 252 | 2023 | 491 | 51 (10.4%) / 1 (0.2%) / 439 (89.4%) | -4.48 | -3.70 | -11.32 / 2.02 | 5,890/6,048 |
| 252 | 2024 | 495 | 73 (14.7%) / 0 (0.0%) / 422 (85.3%) | -2.05 | -2.08 | -6.53 / 3.29 | 5,923/6,048 |
| 252 | 2025 | No mature windows | — | — | — | — | — |

No 252-session window starting in 2025 ends by December 31, 2025. November and December 2025 also lack mature 63-session windows within the study period. These immature windows were not scored.

## Waiting diagnostics

These diagnostics weight scored windows equally. Waiting sessions count opening sessions before purchase; never-buy windows count the full horizon. Entry-price difference compares split-adjusted purchase prices with the immediate purchase.

| Sessions | Origin year | Mean wait | Median wait | Never bought | Average time in cash | Mean control return during wait (%) | Median entry-price difference (%) | Cash-only better / same / worse |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 63 | 2021-2025 | 20.6 | 8.0 | 4,505 (15.8%) | 32.6% | 1.44 | 0.13 | 3649 / 4 / 852 |
| 63 | 2021 | 16.1 | 4.0 | 615 (10.5%) | 25.6% | 1.73 | 0.00 | 462 / 0 / 153 |
| 63 | 2022 | 23.3 | 14.0 | 1,043 (17.7%) | 37.0% | 0.40 | 0.36 | 952 / 0 / 91 |
| 63 | 2023 | 23.2 | 11.0 | 1,159 (19.7%) | 36.9% | 2.41 | 1.50 | 846 / 3 / 310 |
| 63 | 2024 | 18.2 | 4.0 | 779 (13.2%) | 28.8% | 1.24 | 0.00 | 617 / 0 / 162 |
| 63 | 2025 | 22.2 | 11.0 | 909 (18.3%) | 35.3% | 1.41 | 0.87 | 772 / 1 / 136 |
| 252 | 2021-2025 | 28.0 | 7.0 | 127 (0.5%) | 11.1% | 1.90 | 0.00 | 92 / 0 / 35 |
| 252 | 2021 | 21.6 | 4.0 | 19 (0.3%) | 8.6% | 1.74 | 0.00 | 19 / 0 / 0 |
| 252 | 2022 | 31.2 | 14.0 | 29 (0.5%) | 12.4% | 0.87 | 0.00 | 24 / 0 / 5 |
| 252 | 2023 | 35.4 | 11.0 | 65 (1.1%) | 14.0% | 3.36 | 0.77 | 35 / 0 / 30 |
| 252 | 2024 | 24.0 | 4.0 | 14 (0.2%) | 9.5% | 1.63 | 0.00 | 14 / 0 / 0 |

Cash-only wins occur because the stock declined while the account held cash; they are not successful purchases. Further distributions, including dollar-equivalent waiting cash and positive and negative returns during waiting, are in [summary.csv](../research_artifacts/analyze-entry-validation-v1/summary.csv).

| Sessions | Group | Windows | Mean gap | Median gap | Contribution to mean gap |
| --- | --- | --- | --- | --- | --- |
| 63 | Immediate entry | 9,620 | 0.00 | 0.00 | 0.00 |
| 63 | Delayed entry | 14,359 | -5.72 | -4.46 | -2.88 |
| 63 | Never bought | 4,505 | 8.71 | 7.62 | 1.38 |
| 252 | Immediate entry | 8,067 | 0.00 | 0.00 | 0.00 |
| 252 | Delayed entry | 15,334 | -3.77 | -3.46 | -2.46 |
| 252 | Never bought | 127 | 18.75 | 17.38 | 0.10 |

## Additional context

| Sessions | Stocks > +1 pp (%) | Stocks < −1 pp (%) | Mean rules return (%) | Mean control return (%) | Mean rules max drawdown (%) | Mean control max drawdown (%) | Fills at/below signal stop |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 63 | 3.8 | 67.1 | 2.37 | 3.87 | -9.90 | -13.82 | 155 |
| 252 | 5.7 | 81.4 | 11.37 | 13.73 | -24.65 | -25.94 | 170 |

The ±1 percentage-point columns are descriptive context. Returns and daily-close drawdowns in this table are averages across windows. The last column records fills that the earlier no-force study would have canceled; this study follows the current protocol and retains those fills.

| Sessions | Secondary aggregation | Units | Better / same / worse (%) | Mean gap | Median gap |
| --- | --- | --- | --- | --- | --- |
| 63 | stocks_equal_windows | 496 | 10.1 / 0.4 / 89.5 | -1.55 | -1.51 |
| 63 | overlapping_windows | 28484 | 20.3 / 33.9 / 45.8 | -1.50 | 0.00 |
| 252 | stocks_equal_windows | 495 | 8.3 / 0.0 / 91.7 | -2.37 | -2.29 |
| 252 | overlapping_windows | 23528 | 17.5 / 34.4 / 48.2 | -2.36 | 0.00 |

Supplementary index context, matched to the same scored stock windows:

| Index | Sessions | Mean index return (%) | Rules minus index (pp) | Immediate stock minus index (pp) |
| --- | --- | --- | --- | --- |
| SPY | 63 | 3.73 | -1.36 | 0.14 |
| SPY | 252 | 12.50 | -1.13 | 1.23 |
| QQQ | 63 | 4.27 | -1.90 | -0.40 |
| QQQ | 252 | 14.66 | -3.29 | -0.93 |

## Coverage and exclusions

| Ticker | Reason |
| --- | --- |
| AES | $AES: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 |
| FDXF | $FDXF: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 |
| HOLX | $HOLX: possibly delisted; no timezone found |
| HONA | $HONA: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 |
| HUBB | Inconsistent OHLC range. |
| TECH | $TECH: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 |
| VYLR | $VYLR: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 |

The previous study's HOLX, HUBB, and VYLR exclusions remain. HUBB has inconsistent OHLC data on May 5, 2021. AES and TECH also returned no data on a retry. No replacement securities were substituted. Q had valid data but no scored window because its downloaded history began in October 2025.

| Blocked paired-window reason | Windows |
| --- | --- |
| not_listed_or_no_history_at_origin | 614 |
| source_unavailable: $HONA: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 | 106 |
| source_unavailable: $AES: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 | 106 |
| source_unavailable: $FDXF: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 | 106 |
| source_unavailable: $HOLX: possibly delisted; no timezone found | 106 |
| source_unavailable: $TECH: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 | 106 |
| source_unavailable: Inconsistent OHLC range. | 106 |
| source_unavailable: $VYLR: Data doesn't exist for startDate = 1544158800, endDate = 1767243600 | 106 |
| fewer_than_50_origin_bars | 56 |

Every blocked window is retained in the per-window export. See [exclusions.csv](../research_artifacts/analyze-entry-validation-v1/exclusions.csv) for counts by ticker.

## Verification

- 52 fidelity and boundary checks passed with 0 mismatches before the return calculation.
- 311,680 distinct stock-session signals were computed with the original adapter.
- Independent provider-unit accounting reconciled every terminal account; maximum difference $1.46e-11 USD.
- Export audit checked 1,292,533 decisions, 104,024 account ledgers, and 23,528 pairs of horizons, with 0 errors.
- Comparing two-year inputs with the longer available downloaded prefix changed the action at 1 of 16 checkpoints. ABNB on 2022-11-25: two-year `avoid`, available prefix `hold_off`. The longer prefix begins in December 2018, so it is not a complete earlier-history dataset. The reported results use only two-year inputs.

## Full management

The separate APP_FIXED convention was not rerun. Archived notes document a $100,000 account, 1% risk, a 25% position cap, starter/normal/full fractions, one-third trims, and break-even stops. At the time of the entry-only run, the original Notion attachment could not be retrieved, so the run recorded an unavailable-code blocker. Codex subsequently supplied selected original execution code and contract/QA documents in [the archived reference supplement](../research_handoff/app_fixed_reference/README.md). That removes the missing-code blocker for examining repeated additions, instruction priority, targets and reentry. A current-adapter management replay still requires dependency/source mapping, transition fixtures and independent accounting verification; it has not been executed. The original completion-time status remains preserved in [app-fixed-status.json](../research_artifacts/analyze-entry-validation-v1/app-fixed-status.json).

Previous results are preserved unchanged in [previous/](../research_artifacts/analyze-entry-validation-v1/previous/). In the earlier continuous APP_FIXED study, 120 of 485 stocks beat holding and 365 lagged, with a mean account gap of −18.34 percentage points under lagged cash yield. With zero cash yield, 80 of 485 beat holding. Those results use different sizing, dates, and management and are not pooled with this entry-only test.

## Limitations

Monthly windows overlap, the same stocks recur across years, and some issuers have multiple share classes. The history was previously inspected. Delisted securities and historical index membership are absent, and provider data may have been revised. Complex corporate actions follow the provider's recorded adjustments. The test isolates entry timing and does not model discretionary sizing or exits.

## Files and reproduction

- [Frozen inputs, policy, and source hashes](../research_artifacts/analyze-entry-validation-v1/frozen-manifest.json)
- [Per-window results](../research_artifacts/analyze-entry-validation-v1/windows.csv.gz), [stock-year results](../research_artifacts/analyze-entry-validation-v1/stock-year.csv), [stock results](../research_artifacts/analyze-entry-validation-v1/stocks.csv)
- [Action, cash, and share ledger](../research_artifacts/analyze-entry-validation-v1/action-ledger.csv.gz), [decision tape](../research_artifacts/analyze-entry-validation-v1/signals.csv.gz)
- [Summary counts](../research_artifacts/analyze-entry-validation-v1/summary.json), [fidelity checks](../research_artifacts/analyze-entry-validation-v1/qa.json), [export audit](../research_artifacts/analyze-entry-validation-v1/export-audit.json)
- [Standalone dashboard](../research_artifacts/analyze-entry-validation-v1/dashboard.html)

Raw daily provider files are not committed. To reproduce with a new download, use a separate output directory because provider revisions can change the data:

```bash
python3 scripts/download_validation_inputs.py --start 2020-03-01 --end 2025-12-31 --universe-file research/analyze-entry-validation-v1/universe.json --output-dir /tmp/analyze-download
python3 scripts/analyze_entry_validation.py freeze --download /tmp/analyze-download --output /tmp/analyze-results
python3 scripts/analyze_entry_validation.py qa --download /tmp/analyze-download --output /tmp/analyze-results
python3 scripts/analyze_entry_validation.py run --download /tmp/analyze-download --output /tmp/analyze-results --cache /tmp/analyze-cache
python3 scripts/report_analyze_entry_validation.py --output /tmp/analyze-results --doc /tmp/analyze-results/report.md
```

The downloader exits with an error if any symbol is unavailable, while retaining successful files and recording failures. The freeze step records those failures explicitly.

## Independent Codex export review

The separate `scripts/audit_analyze_entry_exports.py` recomputed stock/year aggregation and primary better/same/worse counts without calling the study accounting helpers. It checked all 52,012 scored windows for arithmetic and first-qualifying-signal/next-open timing against the exported decision tape, and all 104,024 terminal ledger records for cash plus shares times price. These checks passed and reproduced 57/0/439 of 496 and 42/0/453 of 495. See [codex-export-review.json](../research_artifacts/analyze-entry-validation-v1/codex-export-review.json). This verifies export consistency, not independent certification of raw prices, dividends, historic membership or every generated signal.
