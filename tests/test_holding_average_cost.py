from datetime import datetime, timezone
from unittest import mock

import api_repository
import portfolio_context
from position_management import position_management_read


def test_frontend_average_cost_drives_position_assessment():
    receipt = {"action": "watch", "price": 94, "captured_at": datetime.now(timezone.utc).isoformat(),
               "input_snapshot": {"inputs": {"ma50": 90, "ma200": 80}}}
    holding = {"shares": 0, "average_cost": 100, "stop_price": 95, "price": None}
    with mock.patch.object(api_repository, "_workspace_state", return_value={"holdings": {"DEMO": holding}}), \
            mock.patch.object(api_repository.backend_layer, "read_json_table",
                              side_effect=[{"DEMO": {"decision_receipt": receipt}}, {}]):
        result = api_repository.position_assessment("DEMO", "user-a")
    assert result["status"] == "ready"
    assert result["assessment"]["action"] == "Exit"


def test_legacy_entry_price_keeps_precedence():
    read = position_management_read({"entry_price": 100, "average_cost": 50},
                                    {"price": 110, "ma50": 90, "ma200": 80, "action": "watch"})
    assert round(read["pnl_pct"]) == 10


def test_average_cost_is_fallback_position_value():
    holdings = {"DEMO": {"shares": 10, "average_cost": 100}}
    result = portfolio_context.portfolio_recommendation(
        "DEMO", {"action": "watch", "price": 100}, holdings, {}, {}, account_size=10000, risk_per_trade=.01, max_position_pct=.25)
    assert result["current_weight_pct"] == 10
