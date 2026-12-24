# Hosted Analyze contract proposal

Prepared 24 December 2026. This is a narrowly scoped engineering proposal after the source audit in `docs/analyze-buy-hold-sell-audit.md` on [pull request 37](https://github.com/epak2011/desk/pull/37).

It does not change trading rules, invent receipts or prices, activate production, or reopen inspected history for parameter search. Saved negative timing results are not treated as invalidated.

This pull request adds regression tests that lock **current** hosted-source behavior. It does not change production defaults. Choosing a new sizing, trust, or decision-clock policy is a product decision, not a silent repair.

## Current hosted-source reference

The mapped source path on `main` is:

`worker.refresh_market_snapshot` → `tactical.compute` → `apply_extension_execution_overlay` → `build_decision_receipt` → saved `rule_outputs` → `GET /v1/decisions/{ticker}`.

Streamlit `finalize_rule_action_for_ticker` is a second implementation path. This proposal does not establish that Streamlit is currently deployed. Deployment parity remains unverified.

## 1. Deployed parity check

**Do later, read-only.** Compare a deployed frontend Analyze response and backend version to this source map. Evidence may include public receipts, engine version, action, size, trigger, invalidation, and data-trust fields.

**Do not** collect personal holdings, settings, secrets, or account identifiers.

**Accept** only if the deployed receipt fields match the hosted source contract, or the mismatch is listed.

**Current status.** Not done. This environment did not re-verify Render or Lovable.

## 2. Data-trust contract

**Current behavior, locked by tests.**

- `worker.refresh_market_snapshot` builds the saved receipt without attaching `data_trust.assess_decision_data`.
- `decision_contract.build_decision_receipt` stores `{}` when trust is absent.
- `public_contract.decision_payload` treats missing `executable` as true.
- Position assessment treats `executable is False` as `refresh_required`. An empty trust object does not trip that check.

**Proposed backward-compatible contract, not implemented here.**

| Receipt trust | Proposed public meaning |
|---|---|
| `executable: false` | Blocked. Keep current block. |
| `executable: true` | Executable only with an explicit trusted assessment. |
| Missing trust, empty object, or missing `executable` | Explicit `unknown`. Not evidence of executability. |

Legacy receipts without trust must keep rendering. The public `executable` field, Analyze freshness, and any frontend that currently treats missing trust as executable need a compatibility review before the default changes.

**Product ambiguity.** Whether unknown trust should hide the action, show the action with a warning, or keep the current default-true behavior is a product decision.

## 3. Missing entry size

**Current behavior, locked by tests.**

- `tactical.compute` does not set `entry_size`.
- The extension overlay sets `starter` or `none` only when it applies to an Enter.
- An ordinary Enter can remain actionable with `entry_size` absent. Receipt invariants flag `entry_size_missing`.
- Analyze wait actions with no size display `0% — wait for an actionable call`. An Enter with no size stays blank.
- Authenticated portfolio recommendation treats a missing size as `starter`, then applies cap, risk, sector, and position constraints.
- Public `GET /v1/decisions/{ticker}` does not attach portfolio context.

Signal strength, advisory display size, and authenticated portfolio sizing are three different fields. This proposal does not invent a normal or full allocation for a missing size.

**Product ambiguity.** A later sizing policy must say which of these is intended:

1. Keep missing size missing on Analyze, and keep the portfolio starter default.
2. Display the current portfolio starter default on Analyze without changing the rules action.
3. Adopt the Streamlit matrix sizes on the hosted path.

Option 3 changes product behavior. It is not a bug-only repair.

## 4. Decision clock

**Current behavior, locked by tests.**

- Hosted `tactical.compute` uses the last downloaded daily close as `price`.
- The shadow hold check excludes today’s date. The hosted action does not.
- Forward paper waits for a settled close after 18:00 America/New_York. That is a research clock, not the hosted snapshot clock.

**Do not** silently move production to a completed-close clock.

**Research convention to freeze for historical comparison.** Completed-session daily bars only; decision after that session’s close; no unfinished intraday bar. Any later production clock change needs timestamps and bar-state provenance: session date, whether the last bar is complete, download time, and receipt `captured_at`.

**Product ambiguity.** Whether hosted Analyze should keep using the latest downloaded daily bar during market hours, or wait for a completed session, is a product decision.

## 5. Versioned Analyze decision contract

**Current reference.** Hosted source uses positional relative strength, MA200 fallback before 200 bars, compute plus extension overlay, and no Streamlit finalizer.

**Later work.** Name one versioned contract shared by replay and hosted source. Keep current behavior as the reference arm. Keep any date-aligned relative-strength repair as a separate named arm. Do not substitute the repair silently.

After that contract is frozen, test entry usefulness and full management separately. Undefined trim fractions and raised-stop prices stay undefined unless explicitly supplied.

Old negative convention results remain convention results. They are not invalidated by this proposal.

## Tests added in this pull request

`tests/test_analyze_hosted_contract.py` records the current defaults above. A later policy change should update those tests in the same commit as the behavior change.

## Out of scope

- Production publication or activation.
- Trading-rule threshold changes or new strategies.
- Historical P&L reruns.
- Personal holdings, settings, or secrets.
- January account reconciliation.
