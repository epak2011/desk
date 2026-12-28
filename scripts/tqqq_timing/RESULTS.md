# TQQQ timing study: executive readout

Source cutoff: 2026-12-18. $10,000 once; zero external costs/taxes/cash yield. Actual ETF expenses/financing embedded. No strategy activated.

## QQQ pullback before buying TQQQ: five-year endpoints

| Pullback | Origins | Better / same / worse vs immediate TQQQ | Median ending | Never bought |
|---|---:|---|---:|---:|
| 5% | 132 | 47.0% / 25.8% / 27.3% | $51,861 | 0 |
| 10% | 132 | 54.5% / 5.3% / 40.2% | $48,077 | 0 |
| 15% | 132 | 41.7% / 1.5% / 56.8% | $42,380 | 0 |
| 20% | 132 | 34.1% / 0.0% / 65.9% | $27,503 | 36 |
| 25% | 132 | 26.5% / 0.0% / 73.5% | $21,843 | 51 |
| 30% | 132 | 14.4% / 0.0% / 85.6% | $10,000 | 78 |
| 35% | 132 | 17.4% / 0.0% / 82.6% | $10,000 | 82 |
| 40% | 132 | 0.0% / 0.0% / 100.0% | $10,000 | 132 |
| 45% | 132 | 0.0% / 0.0% / 100.0% | $10,000 | 132 |
| 50% | 132 | 0.0% / 0.0% / 100.0% | $10,000 | 132 |

## Interpretation

A 10% QQQ pullback is a candidate for further research, not a proven implementation choice: it beat immediate TQQQ in 72/132 five-year origins (54.5%), matched 7 (5.3%) and lagged 53 (40.2%). The early-origin win rate was 48.8% (84 origins), versus 64.6% for 48 later origins. These overlapping samples are not independent confirmations.

Waiting for larger drops often sacrificed substantial upside. At 40–50% QQQ declines, no five-year origin triggered a purchase in this actual-fund history. Cash stayed $10,000 and lagged immediate TQQQ in all 132 five-year cases. This does not establish that such declines cannot happen in the future.

The primary QQQ prior-year negative group has only one January cohort with a mature 1- or 3-year follow-up (January 2023 after 2022), and none for 5/10 years. Flat years have two mature 1/3/5-year cohorts. Do not call these statistically reliable post-bear-market rules.

TQQQ-own pullbacks and prior-year labels are retained separately, not pooled with QQQ context. Actual history starts after 2008, so neither the dot-com crash nor 2008 is a direct TQQQ test. Large close-to-close drawdowns and concentration remain central even when ending returns look strong.

## Completed checks

Fixed protocol committed before calculating outcomes. Independent pandas rolling-high and vector wealth audit reconciles all 10,720 monthly-origin pullback records plus 86 prior-year/horizon records. Summaries retain cash never-trigger cases, immature horizon counts and warm-up exclusions. API packaging and normalizers are tested separately. Source files and hashes are included; no paid model calls.

## Decision

Keep this as research evidence in Strategy Lab. Do not activate a wait-for-deep-pullback rule. The 5–10% cases deserve consideration as conditional entry information, but the evidence does not establish a reliably superior timing policy or justify a personalized TQQQ allocation.
