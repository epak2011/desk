import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

import worker


class WorkerMarketScheduleTests(unittest.TestCase):
    def setUp(self):
        budget = patch("worker.backend.reserve_research_generation", return_value={"allowed": True, "remaining": 6, "cooldown_tickers": []})
        self.budget = budget.start()
        self.addCleanup(budget.stop)

    def test_regime_news_is_us_focused_and_blocks_regional_yahoo_editions(self):
        stories = [
            {"title": "Australian shares rise before RBA decision", "source": "Yahoo Finance Australia", "category": "markets", "impact_score": 99},
            {"title": "ASX miners lift Sydney market", "source": "ABC News", "category": "markets", "impact_score": 98},
            {"title": "Federal Reserve signals patience on interest rates", "source": "Reuters", "category": "economy", "impact_score": 7},
            {"title": "Bank of Japan shock sends global bond yields higher", "source": "Reuters", "category": "markets", "impact_score": 6},
        ]
        selected = worker._select_top_regime_news(stories, limit=5)
        self.assertEqual(
            [row["title"] for row in selected],
            [
                "Federal Reserve signals patience on interest rates",
                "Bank of Japan shock sends global bond yields higher",
            ],
        )

    def test_regime_news_clusters_syndicated_variants_and_caps_top_five(self):
        stories = [
            {"title": "CLARITY Act advances in Senate as crypto bill gains support - Source A", "source": "A", "category": "crypto_policy", "impact_score": 8, "published_at": "2026-09-28T12:00:00Z"},
            {"title": "Crypto CLARITY Act gains support as bill advances in the Senate - Source B", "source": "B", "category": "crypto_policy", "impact_score": 7, "published_at": "2026-09-28T11:00:00Z"},
        ] + [
            {"title": title, "source": "Wire", "category": category, "impact_score": score, "published_at": published}
            for title, category, score, published in (
                ("Federal Reserve signals patience on interest rates", "economy", 5.9, "2026-09-28T09:00:00Z"),
                ("Payroll growth cools while unemployment holds steady", "economy", 5.8, "2026-09-28T08:00:00Z"),
                ("Credit spreads tighten as corporate bonds rally", "markets", 5.7, "2026-09-28T07:00:00Z"),
                ("Oil prices rise after major production disruption", "markets", 5.6, "2026-09-28T06:00:00Z"),
                ("Ethereum ETF demand lifts digital asset flows", "crypto_markets", 5.5, "2026-09-28T05:00:00Z"),
                ("Stablecoin supply expands with liquidity conditions", "crypto_markets", 5.4, "2026-09-28T04:00:00Z"),
            )
        ]
        selected = worker._select_top_regime_news(stories, limit=5)
        self.assertEqual(len(selected), 5)
        self.assertEqual(sum("CLARITY" in row["title"] for row in selected), 1)
        self.assertEqual(selected[0]["related_source_count"], 2)
    @patch("worker.refresh_market_snapshot")
    @patch("worker._flatten_yfinance", return_value=pd.DataFrame({"Close": [1.0]}))
    @patch("worker._download_benchmark")
    @patch("worker.backend.read_json_table_many", return_value={})
    def test_idea_enrichment_refreshes_every_candidate(
        self, _read_many, _download, _flatten, refresh,
    ):
        rows = worker._enrich_idea_candidates(
            [{"ticker": "VRT"}, {"ticker": "ETN"}], refresh=True,
        )
        self.assertEqual({call.args[0] for call in refresh.call_args_list}, {"VRT", "ETN"})
        self.assertEqual([row["_metrics_error"] for row in rows], [None, None])

    @patch("worker.backend.read_json_table_many")
    def test_idea_enrichment_uses_canonical_action_not_theme_score(self, read_many):
        read_many.side_effect = [
            {"VRT": {"last": 120, "change_pct": 1.5, "security_profile": {
                "company_name": "Vertiv", "sector": "Industrials", "market_cap": 50_000_000_000,
            }}},
            {"VRT": {"decision_receipt": {
                "action": "hold_off", "confidence": "Medium", "state": "TRANSITION",
                "data_trust": {"freshness": "fresh"}, "source_as_of": "2026-09-27T12:00:00Z",
            }}},
        ]
        rows = worker._enrich_idea_candidates([{"ticker": "VRT", "score": 99, "theme_fit": "AI power"}])
        self.assertEqual(rows[0]["score"], 99)
        self.assertEqual(rows[0]["_action"], "hold_off")
        self.assertEqual(rows[0]["_action_confidence"], "Medium")
        self.assertEqual(rows[0]["_data_freshness"], "fresh")

    @patch("worker.backend.read_json_table_many")
    def test_idea_enrichment_publishes_display_safe_growth_and_earnings(self, read_many):
        read_many.side_effect = [
            {"VRT": {"security_profile": {
                "revenue_growth": 0.241, "earnings_days": -10,
            }}},
            {"VRT": {}},
        ]
        row = worker._enrich_idea_candidates([{"ticker": "VRT"}])[0]
        self.assertEqual(row["_revenue_growth_pct"], 24.1)
        self.assertIsNone(row["_earnings_days"])

    def test_scheduled_worker_drains_research_jobs(self):
        self.assertIn("full_report", worker.SCHEDULED_SAFE_JOB_TYPES)

    @patch("worker.backend.has_database", return_value=False)
    @patch("worker.argparse.ArgumentParser.parse_args")
    def test_worker_fails_when_database_is_unavailable(self, args, _database):
        args.return_value = type("Args", (), {
            "job_types": "", "maintenance": False, "drain": False,
            "max_runtime_seconds": 0, "once": True, "loop": False,
            "max_jobs": 1, "worker_name": "test", "sleep": 0,
            "market_max_age_minutes": 10,
        })()
        self.assertEqual(worker.main(), 1)

    def test_workflows_fail_loudly_and_trigger_render(self):
        root = Path(__file__).resolve().parents[1]
        worker_workflow = (root / ".github/workflows/desk-worker.yml").read_text()
        deploy_workflow = (root / ".github/workflows/deployment-verification.yml").read_text()
        self.assertNotIn("continue-on-error: true", worker_workflow)
        self.assertIn('exit "$worker_status"', worker_workflow)
        self.assertIn("full_report,idea_discovery", worker_workflow)
        self.assertIn("RENDER_DEPLOY_HOOK_URL", deploy_workflow)
        self.assertIn('curl --fail --silent --show-error --request POST', deploy_workflow)

    @patch("worker._quote_meta", return_value={"company_name": "Demo Inc."})
    @patch("worker.backend.upsert_json_table")
    @patch("worker.tactical.apply_extension_execution_overlay", side_effect=lambda state: state)
    @patch("worker.tactical.compute", return_value={"action": "watch", "price": 100})
    @patch("worker._download_benchmark")
    @patch("worker._download_history")
    def test_research_refresh_preserves_canonical_decision_receipt(
        self, history, benchmark, _compute, _overlay, upsert, _meta
    ):
        dates = pd.bdate_range("2025-01-01", periods=3)
        frame = pd.DataFrame({"Close": [98.0, 99.0, 100.0]}, index=dates)
        history.return_value = frame
        benchmark.return_value = frame
        state, _ = worker._fresh_tactical_state("DEMO")
        self.assertIn("decision_receipt", state)
        rule_write = next(call for call in upsert.call_args_list if call.args[0] == "rule_outputs")
        self.assertIn("decision_receipt", rule_write.args[3])

    @patch("worker._quote_meta", return_value={
        "company_name": "Broadcom Inc.", "sector": "Technology",
        "industry": "Semiconductors", "market_cap": 123456,
    })
    @patch("worker.backend.read_json_table", return_value={})
    def test_market_identity_is_published_for_normal_refresh(self, _read, _meta):
        payload, profile = worker._enrich_market_identity(
            "AVGO", {"ticker": "AVGO", "price": 350, "updated_at": "now"}
        )
        self.assertEqual(payload["company_name"], "Broadcom Inc.")
        self.assertEqual(profile["industry"], "Semiconductors")
        self.assertEqual(profile["market_cap"], 123456)

    @patch("worker._quote_meta", return_value={"company_name": "AVGO", "sector": None})
    @patch("worker.backend.read_json_table", return_value={
        "AVGO": {"company_name": "Broadcom Inc.", "security_profile": {
            "company_name": "Broadcom Inc.", "sector": "Technology",
        }}
    })
    def test_sparse_metadata_does_not_erase_verified_identity(self, _read, _meta):
        payload, profile = worker._enrich_market_identity(
            "AVGO", {"ticker": "AVGO", "price": 350, "updated_at": "now"}
        )
        self.assertEqual(payload["company_name"], "Broadcom Inc.")
        self.assertEqual(profile["sector"], "Technology")

    @patch("worker._quote_meta", return_value={"company_name": "AVGO"})
    @patch("worker.backend.read_json_table", return_value={
        "AVGO": {"security_profile": {
            "company_name": "Broadcom Inc.",
            "earnings_date": "2026-08-05T12:00:00+00:00", "earnings_days": -49,
        }}
    })
    def test_market_identity_purges_cached_past_earnings(self, _read, _meta):
        _, profile = worker._enrich_market_identity(
            "AVGO", {"ticker": "AVGO", "price": 350, "updated_at": "now"}
        )
        self.assertIsNone(profile["earnings_date"])
        self.assertIsNone(profile["earnings_days"])
        self.assertFalse(profile["earnings_verified"])

    @patch("worker.backend.enqueue_job")
    @patch("worker.backend.latest_jobs", return_value=[])
    @patch("worker.backend.stale_watchlist_market_tickers", return_value=["NVDA", "BTC-USD"])
    @patch("worker.market_freshness.worker_should_refresh", side_effect=lambda ticker: ticker == "BTC-USD")
    def test_closed_market_filters_equities_but_keeps_crypto(self, _refresh, _stale, _jobs, enqueue):
        enqueue.return_value = "job-1"
        result = worker.queue_stale_watchlist_market_scan()

        self.assertTrue(result["queued"])
        payload = enqueue.call_args.kwargs["payload"]
        self.assertEqual(payload["tickers"], ["BTC-USD"])

    @patch("worker.backend.enqueue_job")
    @patch("worker.backend.latest_jobs", return_value=[])
    @patch("worker.backend.stale_watchlist_market_tickers", return_value=["NVDA"])
    @patch("worker.market_freshness.worker_should_refresh", return_value=False)
    def test_closed_market_does_not_enqueue_equity_scan(self, _refresh, _stale, _jobs, enqueue):
        result = worker.queue_stale_watchlist_market_scan()

        self.assertFalse(result["queued"])
        enqueue.assert_not_called()

    @patch("worker.backend.enqueue_job", return_value="job-1")
    @patch("worker.backend.latest_jobs")
    @patch("worker.backend.stale_watchlist_market_tickers", return_value=["SATS", "NVDA"])
    @patch("worker.market_freshness.worker_should_refresh", return_value=True)
    def test_repeated_provider_failure_puts_ticker_on_cooldown(
        self, _refresh, _stale, latest_jobs, enqueue
    ):
        now = pd.Timestamp.now(tz="UTC")
        latest_jobs.return_value = [
            {
                "job_type": "watchlist_market_scan",
                "status": "succeeded",
                "completed_at": now,
                "result": {"errors": {"SATS": "quote not found"}},
            }
            for _ in range(3)
        ]

        result = worker.queue_stale_watchlist_market_scan()

        self.assertEqual(result["tickers"], ["NVDA"])
        self.assertEqual(result["cooldown_tickers"], ["SATS"])
        self.assertEqual(enqueue.call_args.kwargs["payload"]["tickers"], ["NVDA"])

    @patch("worker.backend.enqueue_job", return_value="job-1")
    @patch("worker.backend.latest_jobs")
    @patch("worker.backend.stale_watchlist_market_tickers", return_value=["SATS", "NVDA"])
    @patch("worker.market_freshness.worker_should_refresh", return_value=True)
    def test_definitive_unavailable_symbol_is_cooled_down_after_one_failure(
        self, _refresh, _stale, latest_jobs, enqueue
    ):
        latest_jobs.return_value = [{
            "job_type": "watchlist_market_scan",
            "status": "succeeded",
            "completed_at": pd.Timestamp.now(tz="UTC"),
            "result": {"errors": {"SATS": "No data found, symbol may be delisted"}},
        }]

        result = worker.queue_stale_watchlist_market_scan()

        self.assertEqual(result["cooldown_tickers"], ["SATS"])
        self.assertEqual(enqueue.call_args.kwargs["payload"]["tickers"], ["NVDA"])

    @patch("worker._api_key", return_value="test-key")
    @patch("worker.backend.enqueue_job", side_effect=["legacy-job", "missing-job", "stale-job"])
    @patch("worker.backend.read_json_table_many")
    @patch("worker.backend.enabled_watchlist_tickers", return_value=["FRESH", "LEGACY", "MISSING", "STALE"])
    def test_stale_research_refresh_queues_missing_and_old_reports(
        self, _tickers, reports, enqueue, _api_key
    ):
        now = pd.Timestamp.now(tz="UTC")
        reports.return_value = {
            "FRESH": {"_worker_generated_at": (now - pd.Timedelta(days=1)).isoformat()},
            "LEGACY": {"updated_at": now.isoformat()},
            "STALE": {"_worker_generated_at": (now - pd.Timedelta(days=8)).isoformat()},
        }

        result = worker.queue_stale_research_refresh(max_age_days=7, limit=3)

        self.assertTrue(result["queued"])
        self.assertEqual(result["tickers"], ["MISSING", "LEGACY", "STALE"])
        self.assertEqual(result["candidate_count"], 3)
        self.assertEqual(
            [call.kwargs["ticker"] for call in enqueue.call_args_list],
            ["MISSING", "LEGACY", "STALE"],
        )
        self.assertEqual(enqueue.call_args_list[0].args[0], "full_report")
        self.assertEqual(enqueue.call_args_list[0].kwargs["payload"]["reason"], "research_missing")
        self.assertEqual(enqueue.call_args_list[1].kwargs["payload"]["reason"], "research_stale")
        self.assertEqual(enqueue.call_args_list[2].kwargs["payload"]["reason"], "research_stale")
        self.assertEqual(enqueue.call_args_list[2].kwargs["requested_by"], "worker-maintenance")

    @patch("worker._api_key", return_value="")
    @patch("worker.backend.enqueue_job")
    def test_stale_research_refresh_skips_without_claude_key(self, enqueue, _api_key):
        result = worker.queue_stale_research_refresh()

        self.assertFalse(result["queued"])
        self.assertIn("API key", result["reason"])
        enqueue.assert_not_called()

    @patch("worker.market_briefing_sources.collect", return_value={"news":[], "calendar":[], "calendar_coverage":{}, "checked_at":"2026-12-18T12:00:00Z"})
    @patch("worker.backend.upsert_json_table")
    @patch("worker._fetch_regime_news", return_value=([{
        "title": "Digital asset policy update", "url": "https://example.com/story",
        "source": "Example", "published_at": "2026-09-16T12:00:00+00:00",
        "category": "crypto_policy", "impact_score": 4,
    }], {}))
    @patch("worker._macro_regime_inputs", return_value={"hy_oas_bps": 265, "fear_greed": 69})
    @patch("worker._download_history")
    def test_market_regime_job_persists_deterministic_snapshot(self, download, _macro, _news, upsert, _evidence):
        dates = pd.bdate_range("2025-01-01", periods=220)
        download.return_value = pd.DataFrame({"Close": range(100, 320)}, index=dates)
        result = worker.process_job({"job_type": "market_regime_daily", "payload": {}, "ticker": None})
        self.assertIn(result["portfolio_stance"], {"Favorable", "Mixed", "Unfavorable"})
        upsert.assert_called_once()
        self.assertEqual(upsert.call_args.args[0], "market_regime_daily")
        self.assertIn("why_today", result)
        self.assertGreaterEqual(len(result["watch_triggers"]), 3)
        self.assertEqual(len(result["market_highlights"]), 6)
        self.assertEqual(result["news"][0]["category"], "crypto_policy")

    def test_streamlit_parity_pullback_is_mixed_hold_off(self):
        assets = {
            "SPY": {"vs_20d_pct": -0.1, "vs_50d_pct": 1.3, "return_5d_pct": 0.1, "return_20d_pct": -0.7},
            "^VIX": {"last": 15.3, "peak_5d": 15.5, "drop_from_5d_peak_pct": 1.3},
        }
        macro = {"ism": None, "unemployment": 4.1, "unemployment_previous": 4.1,
                 "hy_oas_bps": 265, "yield_curve_bps": 41, "fear_greed": 69}
        result = worker._streamlit_regime_score(assets=assets, macro=macro)
        self.assertEqual(result["score"], 2)
        self.assertEqual(result["window"], "Mixed")
        self.assertEqual(result["timing"], "Pullback watch")
        self.assertEqual(result["action"], "Hold Off")

    def test_regime_context_changes_with_current_market_inputs(self):
        constructive_assets = {
            "SPY": {"last": 600, "vs_20d_pct": 2, "vs_50d_pct": 5, "return_20d_pct": 4},
            "RSP": {"last": 180, "return_20d_pct": 4},
            "HYG": {"last": 80, "return_20d_pct": 1},
            "^VIX": {"last": 16},
        }
        weak_assets = {
            "SPY": {"last": 520, "vs_20d_pct": -4, "vs_50d_pct": -7, "return_20d_pct": -8},
            "RSP": {"last": 150, "return_20d_pct": -12},
            "HYG": {"last": 70, "return_20d_pct": -5},
            "^VIX": {"last": 36},
        }
        strong = worker._regime_decision_context(stance="Risk On", score=6, assets=constructive_assets, errors={})
        weak = worker._regime_decision_context(stance="Risk Off", score=-6, assets=weak_assets, errors={})
        self.assertEqual(strong["opportunity_action"], "enter")
        self.assertEqual(weak["opportunity_action"], "avoid")
        self.assertNotEqual(strong["why_today"], weak["why_today"])
        self.assertTrue(weak["risks"])

    @patch("worker.backend.enqueue_job", return_value="job-1")
    @patch("worker.backend.read_json_table")
    @patch("worker.backend.latest_jobs")
    def test_schema_upgrade_forces_same_day_regime_refresh(self, latest_jobs, read_regime, enqueue):
        latest_jobs.return_value = [{
            "job_type": "market_regime_daily", "status": "succeeded",
            "created_at": pd.Timestamp.today(),
        }]
        read_regime.return_value = {"today": {
            "schema_version": worker.MARKET_REGIME_SCHEMA_VERSION - 1,
            "crypto_regime": {"model_version": worker.CRYPTO_REGIME_MODEL_VERSION},
        }}
        result = worker.queue_scheduled_backend_maintenance()
        self.assertIn("market_regime_daily", result["queued"])
        self.assertTrue(any(call.args[0] == "market_regime_daily" for call in enqueue.call_args_list))

    @patch("worker.refresh_market_regime_daily", return_value={"day": "2026-09-04"})
    @patch("worker.refresh_market_snapshot", side_effect=lambda ticker, bench=None, **download_times: {"ticker": ticker})
    @patch("worker._download_benchmark", return_value=pd.DataFrame({"Close": [1, 2]}))
    @patch("worker.backend.read_json_table_many", return_value={})
    @patch("worker.backend.enabled_watchlist_tickers", return_value=["NVDA", "AAPL"])
    def test_repair_job_refreshes_durable_watchlist_rows(self, _tickers, _rows, _bench, _refresh, _regime):
        result = worker.process_job({"job_type": "repair_missing_data", "payload": {}, "ticker": None})
        self.assertEqual(result["checked"], 2)
        self.assertEqual(result["missing"], 2)
        self.assertEqual(result["repaired"], 2)
        self.assertTrue(result["regime_updated"])
        for call in _refresh.call_args_list:
            self.assertLessEqual(
                call.kwargs["benchmark_download_started_at"],
                call.kwargs["benchmark_downloaded_at"],
            )


if __name__ == "__main__":
    unittest.main()
