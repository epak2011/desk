import json
from unittest import mock

import api_repository


def test_system_health_does_not_expose_other_users_jobs():
    jobs = [
        {"id": "j1", "job_type": "idea_discovery", "ticker": None, "status": "succeeded",
         "result": {"query": "private theme"}, "error": None},
        {"id": "j2", "job_type": "full_report", "ticker": "OTHR", "status": "failed",
         "result": {}, "error": "raw provider detail"},
        {"id": "j3", "job_type": "market_snapshot", "ticker": "DEMO", "status": "queued",
         "result": {}, "error": None},
    ]
    backend = api_repository.backend_layer
    with mock.patch.object(api_repository, "_workspace_state", return_value={"watchlist": ["DEMO"]}), \
            mock.patch.object(backend, "read_json_table_many", return_value={}), \
            mock.patch.object(backend, "latest_jobs", return_value=jobs), \
            mock.patch.object(backend, "research_retry_states", return_value={}), \
            mock.patch.object(backend, "has_database", return_value=True):
        result = api_repository.system_health("user-a")
    encoded = json.dumps(result["worker_jobs"], default=str)
    for private in ("private theme", "OTHR", "raw provider detail"):
        assert private not in encoded
    assert result["worker_jobs"]["counts"] == {"succeeded": 1, "failed": 1, "queued": 1}
    assert result["worker_jobs"]["recent"][2]["ticker"] == "DEMO"
    assert result["worker_jobs"]["recent"][1]["status"] == "failed"
