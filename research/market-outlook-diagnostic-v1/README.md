# Market Outlook sensitivity diagnostic v1

Research only. This is a descriptive sensitivity check of `worker._streamlit_regime_score` and `crypto_regime.assess`. It does not validate the production policy, and no rule, threshold, or label in production depends on it.

```
python scripts/market_outlook_diagnostic.py --cache /tmp/outlook-cache --out /tmp/outlook-results.json
```

## Protocol

- Inputs are frozen through 2026-12-29. `results.json` records the first and last date, row count, and a hash for each series. Raw series are downloaded on demand and are not redistributed here. FRED serves only about three years of `BAMLH0A0HYM2`, and Yahoo restates adjusted closes, so a later download can differ slightly.
- Each session's close feeds the unmodified production function. Features mirror `worker._series_snapshot`.
- ISM is fixed at 52, so the −3 manufacturing penalty never fires and the yield-curve penalty always can. The macro component is untested.
- High-yield spread and yield curve are lagged one observation. Crypto Fear & Greed uses the same UTC date. Sessions missing an input are dropped.
- `with_credit_2024` starts 2024-01-03. `without_credit_2018` starts 2018-03-01 with credit omitted, which makes Favorable rare.
- `f10`, `f20`, `f60` are mean SPY total returns in percent over the next 10, 20, and 60 sessions. `dip20` is the mean of the lowest close in the next 20 sessions relative to the signal close. Windows overlap, there are no costs, and execution at the signal close is assumed.
- `without_sentiment` passes no Fear & Greed. `3_close_confirmation` changes stance only after three identical closes.
- Crypto uses a rolling 730-day high and the production 89-interval "90-day" return.

## Headline results, 2024-01-03 to 2026-12-29 (750 sessions)

| Stance | Share | Next 20d | Next 60d | Mean worst dip, 20d |
| --- | --- | --- | --- | --- |
| Favorable | 48.4% | +0.85% | +2.27% | −1.90% |
| Mixed | 32.1% | +1.55% | +4.66% | −1.99% |
| Unfavorable | 19.5% | +2.04% | +7.85% | −3.56% |

Stance changed 42.3 times a year with a median run of 2 sessions; 56 of 126 changes reversed within 5 sessions. Three-close confirmation gave 13.4 changes a year. Removing sentiment changed the score on 12.0% of sessions, the stance on 3.2%, and timing on 24.9%.

## Limits

One mostly rising regime, overlapping windows, no holdout, no transaction costs, no portfolio simulation, and no measurement of delayed protection. These results motivate separately versioned candidates. They do not justify a live change.

## Series identity

Checked against FRED on 2026-12-30.

| Field | Series | Units and basis |
| --- | --- | --- |
| `fed_now` | WALCL, Fed total assets | $ millions, Wednesday level |
| `rrp_now` | WLRRAL, total Fed reverse repurchase liabilities | $ millions, Wednesday level |
| `tga_now` | WTREGEN, Treasury General Account | $ millions, week average |
| (not used) | RRPONTSYD, overnight reverse repo operations | $ billions, daily |
| `hy_oas_bps` | BAMLH0A0HYM2 | percent × 100, daily |
| `yield_curve_bps` | T10Y2Y | percent × 100, daily |
| `unemployment` | UNRATE | percent, monthly, dated to the reference month |

`observations[*].observed_at` holds reference dates. Release dates are not stored.

## Research HTTP 400

- The only sanitized diagnostic is `BadRequestError`, status 400, reason `provider_unavailable` (2026-12-30). The provider message is discarded by design.
- 2026-12-19: `f6f256a` removed `allowed_domains` to restore "the original research request shape".
- 2026-12-21 morning: without `allowed_domains`, the provider accepted the request and returned 27 search URLs (workflow run 50840902339). No story passed validation.
- 2026-12-21 19:11 UTC: `edaea33` added `allowed_domains` back with all `TRUSTED_DOMAINS`. The other changes in that commit touch prompt text only.
- 2026-12-23 onward: receipts show `provider_unavailable` (run 51421304504).
- The model `claude-haiku-4-5-20251001` is listed as active and supported by `web_search_20250305`. Anthropic documents that a domain its crawler cannot access is rejected, and that disabled web search or conflicting organization domain settings also return 400.

`allowed_domains` is the most likely cause. It is unconfirmed because no paid call was made. Recording an allowlisted failure code for domain rejection would confirm it on the next scheduled run.
