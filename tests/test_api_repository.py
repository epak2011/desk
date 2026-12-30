import unittest
from datetime import datetime, timezone
from unittest import mock

import api_repository
import canonical_alerts


class ApiRepositoryTests(unittest.TestCase):
    def test_attention_rejects_expired_or_blocked_price_events(self):
        for trust in [{"freshness": "expired"}, {"executable": False},
                      {"status": "blocked"}, {"price_age_kind": "stale"}]:
            with self.subTest(trust=trust):
                rows = api_repository._attention_events(
                    ["AAPL"], holdings={}, markets={"AAPL": {"price": 90, "source_bar": {
                        "date": canonical_alerts._expected_session(datetime.now(timezone.utc)).isoformat(),
                        "retrieved_at": datetime.now(timezone.utc).isoformat()}}},
                    rules={"AAPL": {"decision_receipt": {
                        "action": "enter_now", "data_trust": trust,
                        "captured_at": datetime.now(timezone.utc).isoformat(),
                        "input_snapshot": {"source_as_of": datetime.now(timezone.utc).isoformat()},
                        "invalidation": {"price": 95},
                    }, "trigger_monitor": {"status": "now"}}},
                )
                self.assertFalse({r["kind"] for r in rows} & {
                    "trigger_fired", "near_trigger", "invalidation",
                })

    def test_decision_returns_only_saved_canonical_receipt(self):
        rows = {"DEMO": {"decision_receipt": {
            "receipt_id": "r1", "ticker": "DEMO", "engine_version": "v1",
            "action": "watch", "trigger": {"price": 105}, "invalidation": {"price": 92},
            "private_note": "do not expose",
        }}}
        with mock.patch.object(api_repository.backend_layer, "read_json_table", side_effect=[rows, {}, {}, {}]):
            payload = api_repository.decision("demo")
        self.assertEqual(payload["decision"]["ticker"], "DEMO")
        self.assertNotIn("private_note", payload["decision"])
        self.assertEqual(payload["research"]["status"], "unavailable")

    def test_decision_includes_saved_research_without_changing_action(self):
        rule = {"DEMO": {"decision_receipt": {
            "ticker": "DEMO", "action": "watch", "engine_version": "rules-v1",
        }}}
        report = {"DEMO": {
            "pm": {"thesis": "A specific business thesis.", "drivers": ["Driver one"],
                   "risks": ["Risk one"], "valuation": "Valuation context."},
            "dossier": {"pm_narrative": "The company sells workflow software to enterprises.",
                        "quality": {"tier": "B"}},
            "meta": {"company_name": "Demo Inc."},
            "_worker_generated_at": datetime.now(timezone.utc).isoformat(),
        }}
        with mock.patch.object(
            api_repository.backend_layer, "read_json_table",
            side_effect=[rule, report, {}, {"DEMO": {"company_name": "Old name"}}],
        ):
            payload = api_repository.decision("DEMO")
        self.assertEqual(payload["decision"]["action"], "watch")
        self.assertEqual(payload["research"]["status"], "ready")
        self.assertEqual(payload["research"]["company_name"], "Demo Inc.")
        self.assertEqual(payload["security_profile"]["company_name"], "Demo Inc.")
        self.assertIn("workflow software", payload["research"]["company_overview"])
        self.assertEqual(payload["research"]["quality"]["tier"], "B")

    def test_verified_business_summary_precedes_tactical_research_fallback(self):
        rule = {"NVDA": {"decision_receipt": {
            "ticker": "NVDA", "action": "watch", "engine_version": "rules-v1",
        }}}
        report = {"NVDA": {
            "pm": {"thesis": "NVDA is a monitor/watch candidate."},
            "dossier": {"pm_narrative": "Technical setup commentary."},
            "meta": {
                "company_name": "NVIDIA Corporation",
                "long_business_summary": "NVIDIA designs accelerated-computing platforms for data centers and gaming customers.",
            },
            "_worker_generated_at": datetime.now(timezone.utc).isoformat(),
        }}
        with mock.patch.object(
            api_repository.backend_layer, "read_json_table",
            side_effect=[rule, report, {}, {}],
        ):
            payload = api_repository.decision("NVDA")
        self.assertIn("accelerated-computing platforms", payload["research"]["company_overview"])
        self.assertNotIn("monitor/watch", payload["research"]["company_overview"])

    def test_decision_never_fabricates_missing_receipt(self):
        with (
            mock.patch.object(api_repository.backend_layer, "read_json_table", return_value={"DEMO": {"action": "watch"}}),
            self.assertRaises(api_repository.NotFoundError),
        ):
            api_repository.decision("DEMO")

    def test_invalid_ticker_is_rejected(self):
        with self.assertRaises(ValueError):
            api_repository.normalize_ticker("../../secret")

    def test_watchlist_uses_user_state_and_saved_rows(self):
        state = {"watchlist": ["DEMO"], "_revision": "abc"}
        with (
            mock.patch.object(api_repository, "_workspace_state", return_value=state),
            mock.patch.object(api_repository.backend_layer, "read_json_table_many", side_effect=[
                {"DEMO": {"decision_receipt": {"action": "watch", "trigger": {"price": 105}, "invalidation": {"price": 92}}}},
                {"DEMO": {"price": 100, "change_pct": 1.2}},
            ]),
        ):
            payload = api_repository.watchlist("trusted-user-id")
        self.assertEqual(payload["items"][0]["ticker"], "DEMO")
        self.assertEqual(payload["items"][0]["trigger_price"], 105)

    def test_portfolio_uses_streamlit_root_risk_settings_and_publishes_summary(self):
        state = {
            "holdings": {"AAPL": {"shares": 100, "entry_price": 150}},
            "account_size": 50000,
            "risk_per_trade": 0.02,
            "max_position_pct": 0.30,
            "settings": {"account_size": 999999},
            "_revision": "abc",
        }
        with (
            mock.patch.object(api_repository, "_workspace_state", return_value=state),
            mock.patch.object(api_repository.backend_layer, "read_json_table_many", side_effect=[
                {"AAPL": {"price": 200, "security_profile": {"sector": "Technology"}}},
                {"AAPL": {"decision_receipt": {
                    "action": "watch", "price": 200, "invalidation": {"price": 180},
                }}},
            ]),
        ):
            payload = api_repository.portfolio("trusted-user-id")
        workspace = payload["workspace"]
        self.assertEqual(workspace["settings"]["account_size"], 50000)
        self.assertEqual(workspace["risk_per_trade"], 0.02)
        self.assertEqual(workspace["portfolio_risk_summary"]["gross_position_value"], 20000)
        self.assertEqual(workspace["portfolio_risk_summary"]["gross_exposure_pct"], 40.0)
        self.assertEqual(workspace["portfolio_risk_summary"]["largest_positions"][0]["ticker"], "AAPL")

    @mock.patch.object(api_repository.backend_layer, "enqueue_job", return_value="regime-job")
    def test_regime_refresh_is_user_scoped(self, enqueue):
        payload = api_repository.request_regime("user-1")
        self.assertEqual(payload["poll_url"], "/v1/regime-requests/regime-job")
        enqueue.assert_called_once_with(
            "market_regime_daily", payload={"source": "frontend_api"}, priority=20,
            requested_by="api:user-1", dedupe_active=True,
        )

    def test_missing_decision_is_queued_for_authenticated_user(self):
        with (
            mock.patch.object(api_repository, "decision", side_effect=api_repository.NotFoundError("missing")),
            mock.patch.object(api_repository.backend_layer, "enqueue_job", return_value="job-1") as enqueue,
        ):
            payload = api_repository.request_decision("goog", "user-1")
        self.assertEqual(payload["status"], "queued")
        self.assertEqual(payload["ticker"], "GOOG")
        enqueue.assert_called_once_with(
            "market_snapshot", ticker="GOOG", priority=20, requested_by="api:user-1",
            dedupe_active=False,
        )

    def test_request_status_is_scoped_to_requesting_user(self):
        job = {
            "id": "job-1", "job_type": "market_snapshot", "ticker": "GOOG",
            "status": "queued", "requested_by": "api:another-user",
        }
        with (
            mock.patch.object(api_repository.backend_layer, "get_job", return_value=job),
            self.assertRaises(api_repository.NotFoundError),
        ):
            api_repository.analysis_request("job-1", "user-1")

    def test_missing_research_is_queued_for_authenticated_user(self):
        saved = {"research": {"status": "unavailable"}}
        with (
            mock.patch.object(api_repository, "decision", return_value=saved),
            mock.patch.object(api_repository.backend_layer, "enqueue_job", return_value="job-2") as enqueue,
        ):
            payload = api_repository.request_research("dash", "user-1")
        self.assertEqual(payload["status"], "queued")
        enqueue.assert_called_once_with(
            "full_report", ticker="DASH", payload={"source": "frontend_api"}, priority=10,
            requested_by="api:user-1", dedupe_active=False,
        )

    def test_existing_research_is_still_refreshed_when_explicitly_requested(self):
        with mock.patch.object(
            api_repository.backend_layer, "enqueue_job", return_value="job-3"
        ) as enqueue:
            payload = api_repository.request_research("nvda", "user-1")
        self.assertEqual(payload["status"], "queued")
        self.assertEqual(payload["request_id"], "job-3")
        enqueue.assert_called_once_with(
            "full_report", ticker="NVDA", payload={"source": "frontend_api"}, priority=10,
            requested_by="api:user-1", dedupe_active=False,
        )

    def test_saved_idea_can_be_rerun_and_metrics_refreshed(self):
        state = {"idea_discovery_runs": [{
            "run_id": "run-1", "query": "Power grid beneficiaries",
            "universe": "VRT, ETN", "result": {"candidates": []},
        }], "_revision": "abc"}
        with (
            mock.patch.object(api_repository, "_workspace_state", return_value=state),
            mock.patch.object(api_repository.backend_layer, "enqueue_job", side_effect=["rerun-job", "metrics-job"]) as enqueue,
        ):
            rerun = api_repository.rerun_ideas("user-1", "run-1")
            refresh = api_repository.refresh_idea_metrics("user-1", "run-1")
        self.assertEqual(rerun["request_id"], "rerun-job")
        self.assertEqual(refresh["request_id"], "metrics-job")
        self.assertEqual(enqueue.call_args_list[0].args[0], "idea_discovery")
        self.assertEqual(enqueue.call_args_list[0].kwargs["payload"]["query"], "Power grid beneficiaries")
        self.assertEqual(enqueue.call_args_list[1].kwargs["payload"]["mode"], "metrics_refresh")

    def test_delete_saved_idea_is_user_scoped(self):
        state = {"idea_discovery_runs": [
            {"run_id": "keep", "query": "Keep this", "result": {}},
            {"run_id": "remove", "query": "Remove this", "result": {}},
        ], "_revision": "abc"}
        saved = {}
        with (
            mock.patch.object(api_repository, "_workspace_state", return_value=state),
            mock.patch.object(api_repository.user_state_store, "save", side_effect=lambda _cur, _user, value: saved.update(value)),
            mock.patch.object(api_repository.backend_layer, "db_connection"),
            mock.patch.object(api_repository, "ideas", return_value={"count": 1}),
        ):
            payload = api_repository.delete_idea_run("user-1", "remove")
        self.assertEqual(payload["count"], 1)
        self.assertEqual([row["run_id"] for row in saved["idea_discovery_runs"]], ["keep"])


if __name__ == "__main__":
    unittest.main()
