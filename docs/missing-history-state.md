# Missing-history state (A4)

## Defect

With 50 to 199 daily bars, `tactical.compute` sets `ma200` to the current price (`tactical.py:1426`). `tech_score_breakdown` does the same (`tactical.py:288`). `data_trust.assess_decision_data` treats a missing `ma200` as incomplete trend history and blocks the decision, so this substitute makes unavailable history look valid. No product specification authorizing the substitute was found. This is an implementation and evidence defect.

## Proposed state

`missing_history.compute` (`missing-history-v1`) wraps the engine:

- With 200 or more bars, the engine result passes through and is marked `history.status = "complete"`.
- With fewer than 200 bars, it returns `action = "insufficient_history"` and `ma200 = None`. Other moving averages appear only when enough bars exist. No setup score, stop, or entry trigger is issued.
- The existing trust check then blocks the receipt, and the receipt explains how many bars are available.

`tactical.py` is unchanged, so frozen studies keep their recorded behavior. The `engine` argument lets this wrap another versioned adapter.

## Before enabling

This adapter is not connected to the live worker. Enabling it would withhold decisions for recently listed tickers. It also needs:

- A frontend display for `insufficient_history`, which `actionDisplay` does not recognize.
- A new engine version so calibration evidence stays separate.
- A decision on whether 200 to 249 bars should also be flagged, because the 200-day slope needs 250 bars and is otherwise reported as 0.
