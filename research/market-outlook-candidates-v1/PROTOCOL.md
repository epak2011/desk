---
cursor:
  subagentId: "bc-5f05354d-87ca-537c-b9fc-7798f7d38543"
---

# Market Outlook candidate comparison, protocol v1

Fixed on 2026-12-30 before any candidate result in this study was computed. `protocol.sha256` records the hash of this file. Offline research only. Each candidate changes one thing and is compared with the production rules on the same sessions.

## Periods and what was already seen

- **Holdout (H): 1998-01-02 to 2018-02-28.** Not examined in this review. Four blocks: 1998–2002, 2003–2007, 2008–2012, 2013–Feb 2018. This is an earlier period, so it is a backward holdout. It is not truly unseen: whoever chose the production thresholds knew this history, and the 2000–02 and 2008 declines are common knowledge.
- **Seen (S): 2018-03-01 to 2026-12-29.** Examined in the earlier diagnostic, which motivated these candidates. Three blocks: Mar 2018–2020, 2021–2023, 2024–2026. The earlier diagnostic held ISM constant and omitted credit before 2024, so this rerun differs, but the market path is the same.
- Crypto Fear & Greed starts in February 2018. Candidates that depend on it have **no unseen period**. They are judged on S, and their best verdict is "held up on seen data only".
- RSP starts in 2003, so the breadth candidate has three holdout blocks (from 2003-06).
- No truly unseen forward period exists for any candidate.

## Inputs

- SPY, RSP adjusted closes and VIX from Yahoo Finance. Features mirror `worker._series_snapshot`.
- High-yield spread (BAMLH0A0HYM2), T10Y2Y and DTB3 use the latest value dated before the signal session.
- ISM for month M is usable from the second trading session of month M+1. The series is a later vintage, so annual seasonal revisions leak slightly.
- Fear & Greed uses the value dated the same UTC day (published at 00:00 UTC), carried forward at most 3 days. Before 2018 it is absent and contributes nothing.
- The baseline is a copy of `worker._streamlit_regime_score`, checked against the original on every session.

## Simulation

Stance maps to SPY exposure: Favorable 100%, Mixed 50%, Unfavorable 0%. The rest earns the 3-month T-bill rate. A signal at close t trades at close t+1. Cost is 5 bps of traded value. Production advice concerns new money, so this is a stylized mapping.

Metrics: Sharpe ratio of daily excess returns; CAGR; maximum drawdown; turnover per year; stance changes per year; false reversals per year (a change undone within 5 sessions); risk separation = Spearman correlation between stance and the lowest close in the 20 sessions after execution relative to the execution price. A 90% interval for the Sharpe difference comes from a paired circular block bootstrap (60-session blocks, 1000 draws, seed 7). It is reported but is not a pass criterion.

## Candidates

Stability
- `confirm3`: the stance changes only after 3 identical closes of a new stance.
- `confirm3_up_only`: downgrades apply at once; upgrades need 3 identical closes.
- `trend_buffer`: SPY counts as above its 50-day average only after closing more than 1% above it, and below only after closing more than 1% below it.

Simplification
- `no_sentiment`: Fear & Greed removed from score and timing. Seen period only.
- `no_curve`: the −1 inverted-curve penalty is removed.

Improvement
- `ma200`: −1 when SPY is below its 200-day average.
- `credit_trend`: replaces the credit level rule with the 60-session change in the spread: −5% or lower +1; +10% or higher −1; +20% or higher −2; otherwise 0.
- `ism_light`: ISM below 50 costs −1 instead of −3. The curve penalty still applies only when ISM is 50 or higher.
- `breadth`: −1 when RSP's 20-day return trails SPY's by more than 1 point (the existing commentary cutoff).
- `vix_fix`: the easing bonus needs a true 20% fall from a 5-day high of at least 25 and VIX at or below 35.

Timing. Each session is one hypothetical purchase. Buying now fills at close t+1; delaying fills at close t+11 and earns T-bills meanwhile. Both are valued at close t+21. The value of a policy is the gain from delaying on the sessions it delays, averaged over all sessions, in basis points. "Delay" means Wait or Pullback watch.
- `timing_retire` (simplification): never delay, versus the production action, which delays only when Favorable.
- `timing_gated` (simplification): delay only when Favorable, versus delaying in any stance.
- `timing_no_sentiment` (simplification): production gating with sentiment removed from timing only. Seen period only.
- `timing_no_pullback_delay` (improvement): Pullback watch no longer delays, versus production gating.

## Pass criteria

Primary period is H, or S where H is unavailable. "Most blocks" means 3 of 4, or 2 of 3.

Insufficient evidence: the candidate changes the stance (or the delay decision) on fewer than 100 sessions, or in fewer than 8 episodes separated by more than 20 sessions, in the primary period.

Stability
1. Stance changes per year at most 60% of baseline, and false reversals per year at most 50%.
2. Sharpe difference at least −0.05 (primary).
3. Sharpe difference at least −0.05 in most blocks.
4. Maximum drawdown no more than 3 points worse.
5. Cost of delayed protection no worse than −1.0 point a year. This is the annualized sum of (candidate − baseline) returns on days the candidate holds more exposure. The cost of delayed re-entry is reported the same way.
6. Sharpe difference in S at least −0.10.

Simplification
1. Sharpe difference at least −0.05 (primary).
2. At least −0.05 in most blocks.
3. Maximum drawdown no more than 2 points worse.
4. Risk separation no more than 0.02 lower.
5. Where S is separate, Sharpe difference in S at least −0.10.

Improvement
1. Sharpe difference at least +0.05 (primary).
2. Above 0 in most blocks.
3. Maximum drawdown no more than 2 points worse.
4. Risk separation no more than 0.02 lower.
5. Sharpe difference in S at least 0.

Timing, in bps per decision
- Simplification: at least −2 (primary); at least −2 in most blocks; where separate, at least −4 in S.
- Improvement: at least +2 (primary); above 0 in most blocks; at least 0 in S.

Verdict: **held up** if every criterion passes; **mixed** if the primary criterion passes and another fails; **did not hold up** if the primary criterion fails.

## Secondary checks (do not change verdicts)

- Walk-forward adoption: at the start of each block after the first, adopt the candidate only if, over all earlier data, it met its primary threshold. Report the stitched result.
- `ism_light` rerun with an alternate ISM vintage.
- Purpose of the score in H: risk separation above 0.10 supports a risk-gauge reading; a positive Spearman correlation above 0.05 between stance and 60-session forward return supports a return-forecast reading.
- Per-label 10-session returns for timing.

Fourteen candidates are tested, so one or two could pass by chance.
