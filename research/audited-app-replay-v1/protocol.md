# Audited current-app return replay v1 — fixed before return calculation

Engine `rules-2026.12-b`, production source revision `a923eb5d9fb5d07e1435c4eb63113728e73ea478`.

Primary: the previously agreed APP_FIXED interpretation, with actual numeric
portfolio sizing, one-third trim once per position and break-even stop raises.
Initial account $100,000; maximum stock sleeve $25,000; other cash earns zero.
Matched same-stock, SPY and QQQ controls each invest $25,000 from the same first
open and leave $75,000 in zero-yield cash. Also show pure fully invested
same-stock/SPY/QQQ references and a separately labeled fully invested technical
control. No added commissions, slippage, taxes or deposits. ETF fund expenses
remain embedded in observed prices, never subtracted twice.

Signals known at completed close fill no earlier than the next eligible open.
The previous completed close seeds the first sample opening decision. Nominal
share units, splits and dividends follow validated provider reconstruction;
end balances mark open positions at the final close, not a fictitious sale.
Continuous calendar-year marks carry existing cash/positions; they are not
fresh annual resets. A calendar year is partial unless the observation covers
the first and last NYSE session of that year. The archive's final bar is not
treated as a completed year. At most one trim per position; raises cannot lower stops.
Discretionary conventions are research assumptions, not actual user fills.

Use the same archived November S&P500-proxy universe and provider vintage as
the earlier study: January 4, 2021–November 5, 2026. Do not splice in December
prices. Later listings remain a separately labeled available-history cohort.
Missing/corrupt prices are explicit exclusions. Current-survivor selection,
revised provider histories, spin-offs and unavailable historical AI/provider
observations remain limitations. This is not historical constituent selection,
fundamental stock-selection performance or literal past app operation.

## Certified cache reuse

Frozen tactical.py and decision_contract.py hashes must match the earlier saved
app tape, and each provider input/tape hash must verify. A resumed stock result
may be reused only after the current provider CSV, SPY, QQQ and manifest hashes
are recomputed and match both the manifest and the hashes stored on that result.
A missing or changed input hash fails the resume and does not return the old curve. A saved state is reusable
only for a completed date with at least 200 stock bars in the worker's two-year
window and EXACTLY matching stock and SPY session indexes. In that case, date
alignment is an identity operation and the history guard only adds metadata.
Recompute all other states using the current pipeline. Independently recompute
source states at deterministic checkpoints for every stock; any mismatch aborts
that stock and cannot silently fall back. Keep counts of reused/recomputed
sessions, source checks, input hashes and exclusions. No historical outcome
selects cache eligibility, parameters, stocks or checkpoints.

Report per-stock better/same/worse counts versus all controls. “Same” means the
absolute difference in ending account value is at most $0.01 on the $100,000
account; percentages use the exact denominator and must sum to 100%. Show mean,
median, quantiles and individual gaps, not only aggregate averages. Do not infer
that past winning names can be identified in advance.

New evidence is versioned; earlier studies are never overwritten or relabeled.
Grok is assigned independent accounting and policy-fidelity review through #70.

The archived QQQ OHLCV/corporate-action file comes from the existing validation
archive (through the same November 5, 2026 close), because the stock archive does
not contain QQQ. Its checksum and path are recorded separately. No new prices or
December data are appended. Dividends stay as cash after ex-date entitlement;
this is not automatic dividend reinvestment. Every passive account is reconciled
against an independent vectorized share/split/dividend calculation.

The primary common-start cohort is kept separate from later listings. Corrected
insufficient-history states are valid observations (waiting in cash), not reasons
to silently discard a stock. A recomputation/cache mismatch is a FAILED test,
not an investment loss, zero return, or eligible price-data exclusion.
