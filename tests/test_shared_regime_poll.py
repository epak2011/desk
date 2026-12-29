from unittest import mock

import pytest

import api_repository


def test_shared_regime_refresh_can_be_polled_by_the_requester():
    job = {"id": "job-1", "job_type": "market_regime_daily", "status": "succeeded",
           "requested_by": "worker-maintenance", "result": {"private": "x"}}
    with mock.patch.object(api_repository.backend_layer, "enqueue_job", return_value="job-1"), \
            mock.patch.object(api_repository.backend_layer, "get_job", return_value=job), \
            mock.patch.object(api_repository, "regime", return_value={"regime": {}}):
        queued = api_repository.request_regime("user-b")
        result = api_repository.regime_request(queued["request_id"], "user-b")
    assert result["status"] == "ready"
    assert "result" not in result and "requested_by" not in result


def test_other_job_types_stay_hidden():
    job = {"id": "job-2", "job_type": "idea_discovery", "status": "queued", "requested_by": "api:user-a"}
    with mock.patch.object(api_repository.backend_layer, "get_job", return_value=job):
        with pytest.raises(api_repository.NotFoundError):
            api_repository.regime_request("job-2", "user-b")
