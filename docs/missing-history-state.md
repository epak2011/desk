# Missing-history state (A4)

## Defect

With 50 to 199 daily bars, `tactical.compute` sets `ma200` to the current price (`tactical.py:1426`). `tech_score_breakdown` does the same (`tactical.py:288`). `data_trust.assess_decision_data` treats a missing `ma200` as incomplete trend history and blocks the decision, so this substitute makes unavailable history look valid. No product specification authorizing the substitute was found. This is an implementation and evidence defect.

## Implemented state

`missing_history.compute` (`missing-history-v1`) wraps the engine:

- With 200 or more bars, the engine result passes through and is marked `history.status = "complete"`.
- With fewer than 200 bars, it returns `action = "insufficient_history"` and `ma200 = None`. Other moving averages appear only when enough bars exist. No setup score, stop, or entry trigger is issued.
- The existing trust check then blocks the receipt, and the receipt explains how many bars are available.

`tactical.py` is unchanged, so frozen studies keep their recorded behavior. The `engine` argument lets this wrap another versioned adapter.

## Live integration and explicit limits

`current_analyze.compute` composes this guard with `date_aligned_rs.compute` under engine version `rules-2026.12-b`. Both worker paths and the legacy Streamlit callers use it; the legacy finalizer returns immediately for insufficient history. The public receipt carries the history metadata, and the frontend labels the state “Not enough price history” with no entry/position signal. This is a missing-input repair, not a bearish call or a new economic threshold.

For 200–249 bars the original action policy remains in effect, while history metadata explicitly marks the MA200 slope unavailable. No new 250-bar entry threshold is introduced. Frozen tactical and registered forward-paper sources remain intact.

Release the backward-compatible frontend display before the backend can begin producing this new action, so older clients do not encounter an unknown display key. Old stored receipts are not rewritten or silently relabeled.
