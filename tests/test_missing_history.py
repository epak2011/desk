import numpy as np
import pandas as pd
import pytest

import data_trust
import decision_contract
import missing_history
import public_contract
import tactical


def frame(n, drift=0.002):
    steps = np.arange(n)
    close = 100 * (1 + drift) ** steps * (1 + 0.02 * np.sin(steps / 5))
    return pd.DataFrame({"Open": close, "High": close * 1.02, "Low": close * 0.98, "Close": close, "Volume": 1e6},
                        index=pd.bdate_range("2025-01-01", periods=n))


BENCH = frame(400, 0.0005)


def test_legacy_engine_substitutes_price_for_ma200():
    stock = frame(120)
    legacy = tactical.compute(stock, BENCH)
    assert legacy["ma200"] == legacy["price"]
    assert data_trust.assess_decision_data(legacy)["executable"] is True


@pytest.mark.parametrize("bars", [50, 99, 120, 199])
def test_short_history_reports_missing_history(bars):
    stock = frame(bars)
    state = missing_history.compute(stock, BENCH)
    assert state["action"] == missing_history.ACTION
    assert state["ma200"] is None
    assert state["ma100"] == (pytest.approx(stock.Close.iloc[-100:].mean()) if bars >= 100 else None)
    assert state["history"] == {"version": missing_history.VERSION, "status": "insufficient",
                                "available_bars": bars, "required_bars": 200, "missing": ["ma200"]}
    assert "stop" not in state and "setup_score" not in state


def test_missing_history_receipt_is_blocked_and_renderable():
    state = missing_history.compute(frame(120), BENCH)
    trust = data_trust.assess_decision_data(state)
    assert trust["status"] == "blocked"
    assert "Required trend history is incomplete." in trust["blocked_reasons"]
    receipt = decision_contract.build_decision_receipt("DEMO", {**state, "data_trust": trust}, engine_version="test")
    assert receipt["input_snapshot"]["inputs"]["ma200"] is None
    assert receipt["trigger"]["price"] is None and receipt["invalidation"]["price"] is None
    assert "120 of 200" in receipt["primary_risk"]
    payload = public_contract.decision_payload(receipt)
    assert payload["executable"] is False
    page = public_contract.analyze_page_payload("DEMO", rule={**state, "decision_receipt": receipt})
    assert page


def test_complete_history_passes_through():
    stock = frame(200)
    legacy, state = tactical.compute(stock, BENCH), missing_history.compute(stock, BENCH)
    assert state["action"] == legacy["action"] and state["ma200"] == legacy["ma200"]
    assert state["history"]["status"] == "complete"


def test_adapter_composes_with_another_engine():
    calls = []
    engine = lambda stock, bench, atr: calls.append(len(stock)) or {"action": "watch", "ma200": 1.0}
    assert missing_history.compute(frame(150), BENCH, engine=engine)["action"] == missing_history.ACTION
    assert missing_history.compute(frame(250), BENCH, engine=engine)["action"] == "watch"
    assert calls == [250]
