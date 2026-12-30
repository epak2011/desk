from datetime import datetime, timezone
from unittest import mock

import pandas as pd
import pytest

import canonical_alerts
import worker


@pytest.mark.parametrize("refresh", ["refresh_market_snapshot", "_fresh_tactical_state"])
def test_worker_receipt_records_trust_and_changes(refresh):
    frame = pd.DataFrame({"Close": [98.0] * 198 + [99.0, 100.0]}, index=pd.bdate_range(end=canonical_alerts._expected_session(datetime.now(timezone.utc)), periods=200))
    previous = {"DEMO": {"decision_receipt": {"action": "hold_off", "trigger": {}}}}
    with mock.patch.object(worker, "_download_history", return_value=frame), \
            mock.patch.object(worker, "_download_benchmark", return_value=frame), \
            mock.patch.object(worker.tactical, "compute", return_value={"action": "watch", "price": 100, "ma50": 95, "ma200": 90}), \
            mock.patch.object(worker.tactical, "apply_extension_execution_overlay", side_effect=lambda s: s), \
            mock.patch.object(worker, "_quote_meta", return_value={}), \
            mock.patch.object(worker, "_capture_entry_event", return_value=({}, {})), \
            mock.patch.object(worker, "auto_log_rule_decision", return_value=False), \
            mock.patch.object(worker.backend, "read_json_table", side_effect=lambda table, key=None, **k: previous if table == "rule_outputs" else {}), \
            mock.patch.object(worker.backend, "upsert_json_table") as upsert:
        getattr(worker, refresh)("DEMO")
    receipt = next(c.args[3] for c in upsert.call_args_list if c.args[0] == "rule_outputs")["decision_receipt"]
    assert receipt["data_trust"]["status"] == "degraded"
    assert receipt["data_trust"]["executable"] is True
    assert receipt["change_summary"] == ["Action changed from hold off to watch."]
