# January momentum strategy — completed historical review

**Decision: top three is the strongest historical candidate. Do not make the unchanged strategy the app’s default buy recommendation. Keep it an optional high-risk research strategy; automatic activation remains off.**

Completed November 25, 2026. This supersedes the partial 2000s checkpoints below. All requested basket sizes now have a continuous 2000–2025 replay. No primary period remains withheld. This is a completed conditional historical comparison, not proof of future performance or universal certification of the underlying vendor data.

## Exact experiment

| Item | Fixed specification |
|---|---|
| Universe | Historical S&P 500 membership, including recovered acquired/delisted companies; original quality exclusions retained |
| Ranking | Highest preceding calendar-year total returns; full formation history required |
| Ceiling | Strictly below 200%; unchanged for this extension |
| Portfolios | Top 1, 3, 5, 10; equal weights reset each January |
| Execution | First January trading-session close, using signals from the preceding December close |
| Money | $10,000 once; no deposits; all account proceeds reused |
| Returns | Nominal total returns, dividends/distributions reinvested through adjusted-return series; zero costs/taxes |
| Acquisitions | Dated cash/share entitlements; successor exposure retained, cash yields zero until next January |
| Benchmark | SPY total return on the same dates and fill convention |
| Primary periods | 2000–2009, 2010–2025, and continuous 2000–2025; also individual years and fixed stress subperiods |

## Main comparison — annualized returns

| Strategy | 2000–2009 | 2010–2025 | 2000–2025 | 2000–2025 ending $10k | Worst decline, 2000–2025 | Annual SPY wins |
|---|---:|---:|---:|---:|---:|---:|
| Top 1 | -17.8% | 38.6% | 13.3% | $256,872 | -95.3% | 14/26 |
| Top 3 | -0.4% | 28.9% | 16.7% | $552,775 | -85.7% | 16/26 |
| Top 5 | -6.9% | 26.0% | 12.2% | $197,640 | -81.7% | 16/26 |
| Top 10 | -4.0% | 18.5% | 9.3% | $101,057 | -74.6% | 14/26 |
| SPY | -0.9% | 13.9% | 8.0% | $74,488 | -55.2% | — |

## What changes the decision

- Top three is the lead candidate: highest full-history annualized return of the four baskets, and stronger start-date consistency than top five or ten. This changes the earlier research preference that carried top three and top five together.
- The first decade sharply limits the investment case. Top three ended 2009 at $9,622 from $10,000; top five ended at $4,892. Strong 2010–2025 performance cannot erase the experience of an investor living through the earlier losses.
- Top one is unsuitable as the general product default: a 95.3% historical drawdown and weaker full-history return than top three. More names helped company concentration risk, but did not make these portfolios low-risk.
- Beating SPY does not always mean making money. Top three slightly beat SPY over 2000–2009 while losing money in absolute terms.

## Start-date robustness — unchanged strategy

| Basket | Five-year windows beating SPY | Ten-year windows beating SPY | Worst ten-year CAGR |
|---|---:|---:|---:|
| Top 1 | 13/22 | 8/17 | -17.79% |
| Top 3 | 19/22 | 17/17 | -0.39% |
| Top 5 | 15/22 | 10/17 | -6.90% |
| Top 10 | 16/22 | 8/17 | -3.98% |

These are January starts in every available year, ending no later than 2025. Windows overlap heavily and are not independent trials. A 17/17 result is a historical count, not a 100% estimated chance of future success. This test does not establish January is superior to every other month.

## Drawdown and recovery — same continuous account

| Strategy | Worst decline | Peak | Trough | Recovered that peak | Years peak to recovery |
|---|---:|---|---|---|---:|
| Top 1 | -95.3% | 2000-04-07 | 2008-11-20 | 2020-01-02 | 19.7 |
| SPY | -55.2% | 2007-10-09 | 2009-03-09 | 2012-08-16 | 4.9 |
| Top 3 | -85.7% | 2000-09-01 | 2002-10-09 | 2007-06-05 | 6.8 |
| Top 5 | -81.7% | 2000-09-01 | 2008-11-20 | 2016-05-16 | 15.7 |
| Top 10 | -74.6% | 2007-10-09 | 2008-11-20 | 2015-03-05 | 7.4 |

Recovery is nominal total-return wealth, not inflation-adjusted purchasing power. Different strategies reach their worst declines on different dates.

## Execution and accounting robustness

| Check | Finding |
|---|---|
| Top 1: 0, 1 or 5 trading-session delay | Full-history CAGR 11.4%–14.1%; worst drawdown -95.7%–-94.8% |
| Top 3: 0, 1 or 5 trading-session delay | Full-history CAGR 15.5%–17.1%; worst drawdown -85.7%–-82.6% |
| Top 5: 0, 1 or 5 trading-session delay | Full-history CAGR 11.6%–12.9%; worst drawdown -81.7%–-80.7% |
| Top 10: 0, 1 or 5 trading-session delay | Full-history CAGR 8.9%–10.1%; worst drawdown -75.0%–-74.6% |
| Merger cash receipt: 3 versus 10 sessions | All 12 paired comparisons have identical ending wealth; proceeds remain cash until annual rebalance |
| El Paso 2012 warrants | Primary midpoint proxy; zero-to-upper-quote sensitivity retained for 2012 and longer windows |

Delayed-entry convention: if a preselected company was acquired before its delayed purchase, its allocation remains cash until next January. The replay does not invent a purchase or replace the pick after seeing subsequent returns. Delayed SPY accounts use the same first-entry dates.

## Audit completed

| Area | Evidence |
|---|---|
| Portfolio accounting | 152 completed scenario endpoints independently reproduced using lot-return ratios and merger terms; daily components reconcile |
| Prior reported results | 68 matched 2010-onward accounts reproduced to less than one cent |
| Price/return cross-check | 5,954 held-security daily returns compared with recovered raw CRSP RET; none differ by more than 0.5 percentage point |
| Eligibility | All 104 annual basket decisions resolved under the documented conditional source policy; genuine listings distinguished from truncated histories |
| Corporate actions | Verified old/new share-price bases, cash entitlements and relevant termination dates; BellSouth excluded after its pre-entry acquisition |
| Signal timing | Prior December information; no same-close signal-and-execution assumption |
| Trade evidence | Positive signed CRSP prices used where numerical volume is missing; numerical volume never fabricated |
| Unrelated conflicts | Two archived positive-price/zero-volume conflicts occur away from formation dates and do not affect selected holdings or entries |
| Production | Published artifact hash unchanged; no strategy activation or paid/model calls |

The CRSP comparison covers the recovered overlap, not every stock/day, and may share upstream provenance with the candidate dataset. The test still relies on third-party historical prices/membership; raw source rights and global vendor certification are not established. The 200% ceiling and basket ideas were selected during earlier exploration; these results are not a pristine, preregistered independent holdout. Costs, taxes, market impact, personal execution and inflation are outside this requested pure-return test. Fractional-share entitlement and adjusted-total-return reinvestment conventions are modeling assumptions.

## Product recommendation and next step

1. Keep top three as the single lead research variant; retain top one, five, ten and SPY as transparent comparisons. Stop searching more basket sizes or return ceilings on this same history.
2. Present the strategy as **high-return / very high drawdown**, with the 2000s loss, 85.7% worst decline and recovery history beside the return headline. Do not label it a general “buy now” signal or automatically allocate user money.
3. If the product is to make it actionable, the next distinct research question is a predeclared small portfolio allocation alongside a broad-market core, tested historically at the portfolio level. That is a new allocation policy, not a claim this unmodified strategy already meets a risk limit. No new allocation policy was activated in this work.

## Annual results — one continuous account

Percent returns below are December-to-December account changes after the initial first-January-close investment. The first January session of later years belongs to the outgoing holdings before that day’s rebalance. These figures therefore differ from a fresh $10k annual restart; both are retained in the evidence.

| Year | Top 1 | Top 3 | Top 5 | Top 10 | SPY |
|---|---:|---:|---:|---:|---:|
| 2000 | -39.6% | +1.5% | -0.0% | -3.6% | -8.8% |
| 2001 | -58.4% | -42.7% | -42.8% | -19.4% | -11.8% |
| 2002 | -16.9% | -25.4% | -19.2% | -22.4% | -21.6% |
| 2003 | +83.4% | +75.9% | +64.9% | +54.1% | +28.2% |
| 2004 | -33.9% | +24.8% | +12.8% | +14.0% | +10.7% |
| 2005 | +57.6% | +79.7% | +53.4% | +27.4% | +4.8% |
| 2006 | -2.7% | +0.8% | +0.4% | +5.3% | +15.8% |
| 2007 | -3.9% | +14.9% | -9.4% | -3.0% | +5.1% |
| 2008 | -68.4% | -56.3% | -62.1% | -57.6% | -36.8% |
| 2009 | +19.8% | +11.1% | +7.7% | +13.8% | +26.4% |
| 2010 | +67.8% | +53.6% | +48.2% | +42.6% | +15.1% |
| 2011 | -19.6% | -8.9% | -18.2% | -8.8% | +1.9% |
| 2012 | +29.6% | +19.5% | +25.1% | +11.3% | +16.0% |
| 2013 | +9.3% | +49.3% | +39.6% | +40.6% | +32.3% |
| 2014 | +76.5% | +33.6% | +29.1% | +15.8% | +13.5% |
| 2015 | +1.5% | +23.6% | +26.8% | +14.1% | +1.3% |
| 2016 | +9.7% | +6.6% | +51.1% | +19.8% | +12.0% |
| 2017 | -1.5% | +16.0% | +18.7% | +15.5% | +21.7% |
| 2018 | +40.6% | +16.3% | +5.4% | -7.0% | -4.6% |
| 2019 | +134.4% | +46.4% | +21.9% | +33.6% | +31.2% |
| 2020 | +100.0% | +71.6% | +64.5% | +49.1% | +18.4% |
| 2021 | +125.9% | +79.9% | +68.5% | +50.2% | +28.7% |
| 2022 | +49.6% | +25.1% | +6.0% | -9.0% | -18.2% |
| 2023 | -6.5% | -2.6% | +5.6% | +3.6% | +26.2% |
| 2024 | +70.7% | +51.3% | +41.1% | +40.9% | +24.9% |
| 2025 | +38.0% | +16.3% | +15.5% | +10.2% | +17.7% |

## Reproduction evidence

The attached reviewed package contains the full scenario, annual, rolling-window, delay, recovery and event tables; fixed-rule replay/verification scripts; source-fact citations; and input hashes. Raw third-party market datasets, downloaded company PDFs and all credentials are excluded. The standalone HTML dashboard works locally after extracting the package.
