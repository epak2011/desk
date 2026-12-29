import copy
from unittest import mock

import pytest

import worker


@pytest.mark.parametrize("mode", ["generate", "metrics_refresh"])
def test_idea_job_keeps_edits_made_while_it_ran(mode):
    store = {"state": {"watchlist": ["OLD"], "_revision": "before",
                       "idea_discovery_runs": [{"run_id": "r1", "result": {"candidates": []}}]}}

    def enrich(candidates, refresh=False):
        store["state"]["watchlist"] = ["OLD", "NEW"]
        return [{"ticker": "DEMO"}]

    def save(cur, user_id, value):
        store["state"] = copy.deepcopy(value)

    connection = mock.MagicMock()
    with mock.patch.object(worker.backend, "db_connection", return_value=connection), \
            mock.patch.object(worker.user_state_store, "load", side_effect=lambda cur, uid: copy.deepcopy(store["state"])), \
            mock.patch.object(worker.user_state_store, "save", side_effect=save), \
            mock.patch.object(worker, "_api_key", return_value="fixture"), \
            mock.patch.object(worker.idea_discovery, "generate", return_value={"candidates": []}), \
            mock.patch.object(worker, "_enrich_idea_candidates", side_effect=enrich):
        result = worker.process_job({"job_type": "idea_discovery", "payload": {
            "query": "fixture theme", "user_id": "user-a", "mode": mode, "run_id": "r1"}})
    state = store["state"]
    assert state["watchlist"] == ["OLD", "NEW"]
    assert state["idea_discovery_runs"][0]["result"]["candidates"] == [{"ticker": "DEMO"}]
    assert state.get("_revision") != "before"
    assert result["run_id"]
    connection.__enter__.return_value.transaction.assert_called_once()
