"""Additive hosted Analyze contract; all market inputs here are synthetic."""

import copy
import json
import unittest
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd

import analyze_contract
import analyze_decision_adapter as adapter
import portfolio_context
import public_contract
import tactical
import worker


def history(ticker_step=0.35, end="2026-12-24", periods=220):
    import exchange_calendars
    calendar = exchange_calendars.get_calendar("XNYS")
    dates = calendar.sessions_in_range("2025-01-01", end)[-periods:]
    close = pd.Series([100 + n * ticker_step for n in range(len(dates))], index=dates, dtype=float)
    return pd.DataFrame({
        "Open": close, "High": close * 1.01, "Low": close * 0.99,
        "Close": close, "Volume": 1_000_000.0,
    }, index=dates)


class AnalyzeContractImplementationTests(unittest.TestCase):
    def setUp(self):
        self.stock = history()
        self.bench = history(0.15)

    def refresh(self, when="2026-12-24T17:00:00+00:00", compute=None, fresh=False, supplied=False):
        fixed = datetime.fromisoformat(when)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)

        with ExitStack() as stack:
            stack.enter_context(patch("worker.datetime", Clock))
            stack.enter_context(patch("worker.auto_log_rule_decision", return_value=False))
            stack.enter_context(patch("worker._capture_entry_event", return_value=({"status": "unavailable"}, {"eligible": False})))
            stack.enter_context(patch("worker._quote_meta", return_value={"company_name": "Demo Inc."}))
            stack.enter_context(patch("worker.backend.read_json_table", return_value={}))
            upsert = stack.enter_context(patch("worker.backend.upsert_json_table"))
            stack.enter_context(patch("worker._download_benchmark", return_value=self.bench))
            stack.enter_context(patch("worker._download_history", return_value=self.stock))
            overlay = stack.enter_context(patch(
                "tactical.apply_extension_execution_overlay",
                wraps=tactical.apply_extension_execution_overlay,
            ))
            if compute is not None:
                stack.enter_context(patch("tactical.compute", return_value=copy.deepcopy(compute)))
            if fresh:
                worker._fresh_tactical_state("DEMO")
            elif supplied:
                worker.refresh_market_snapshot("DEMO", self.bench)
            else:
                worker.refresh_market_snapshot("DEMO")
            overlay.assert_called_once()
        writes = [c for c in upsert.call_args_list if c.args[0] == "rule_outputs"]
        self.assertEqual(len(writes), 1)
        return writes[0].args[3]

    def enter(self):
        price = float(self.stock["Close"].iloc[-1])
        return {
            "action": "enter_now", "price": price, "entry": price, "stop": price * .94,
            "ma20": price, "ma50": price, "ma200": price, "rsi14": 55,
            "setup_score": 9., "reward_risk": 2., "rs": 1.1, "vol_ratio": 1.,
            "trigger": {"summary": "Enter above the fixture level.",
                        "levels": {"buy_above": price, "abort_below": price * .94}},
        }

    def test_ordinary_enter_persists_unspecified_size_and_intraday_provenance(self):
        saved = self.refresh(compute=self.enter())
        receipt = saved["decision_receipt"]
        self.assertEqual(receipt["action"], "enter_now")
        self.assertIsNone(receipt["entry_size"])
        self.assertEqual(receipt["invariant_issues"], ["entry_size_missing"])
        meta = receipt["analyze_contract"]
        self.assertEqual(meta["version"], "analyze-positional-rs-v1")
        self.assertEqual(meta["trust"]["status"], "trusted")
        self.assertEqual(meta["advisory_size"]["status"], "unspecified")
        self.assertEqual(meta["clock"], "latest_downloaded_daily_bar")
        bar = meta["provenance"]["ticker"]
        self.assertEqual(bar["session"], "2026-12-24")
        self.assertEqual(bar["bar_state"], "unfinished")
        self.assertEqual(bar["downloaded_at"], "2026-12-24T17:00:00+00:00")
        self.assertEqual(bar["session_close"], "2026-12-24T18:00:00+00:00")
        self.assertEqual(meta["provenance"]["benchmark"]["symbol"], "SPY")
        self.assertEqual(receipt["data_trust"], {})
        page = public_contract.analyze_page_payload("DEMO", rule=saved)
        self.assertEqual(page["hero"]["size_now"], "Unspecified")
        self.assertEqual(page["execution_plan"]["size"], "Unspecified")
        json.dumps(receipt, allow_nan=False)

    def test_both_worker_paths_preserve_real_engine_action(self):
        expected = tactical.apply_extension_execution_overlay(tactical.compute(self.stock, self.bench))
        for fresh in (False, True):
            with self.subTest(fresh=fresh):
                saved = self.refresh(when="2026-12-24T18:00:00+00:00", fresh=fresh)
                receipt = saved["decision_receipt"]
                self.assertEqual(receipt["action"], expected["action"])
                self.assertEqual(receipt["price"], round(float(self.stock["Close"].iloc[-1]), 4))
                self.assertEqual(receipt["analyze_contract"]["provenance"]["ticker"]["bar_state"], "completed")
                self.assertTrue(saved["decision_consistency"]["ok"])

    def test_supplied_benchmark_without_download_time_remains_unknown(self):
        receipt = self.refresh(compute=self.enter(), supplied=True)["decision_receipt"]
        bench = receipt["analyze_contract"]["provenance"]["benchmark"]
        self.assertIsNone(bench["downloaded_at"])
        self.assertEqual(bench["bar_state"], "unknown")
        self.assertEqual(receipt["analyze_contract"]["trust"]["status"], "unknown")
        self.assertEqual(receipt["action"], "enter_now")

    def test_stale_source_is_recorded_without_changing_action(self):
        receipt = self.refresh(when="2026-12-28T22:00:00+00:00", compute=self.enter())["decision_receipt"]
        self.assertEqual(receipt["action"], "enter_now")
        self.assertEqual(receipt["analyze_contract"]["trust"]["status"], "blocked")
        view = analyze_contract.public_view(receipt, now="2026-12-28T22:00:00+00:00")
        self.assertIs(view["trust"]["verified_executable"], False)

    def test_saved_trusted_receipt_is_rechecked_when_read(self):
        receipt = self.refresh(compute=self.enter())["decision_receipt"]
        original = copy.deepcopy(receipt)
        weekend = analyze_contract.public_view(receipt, now="2026-12-27T15:00:00+00:00")
        self.assertEqual(weekend["trust"]["status"], "unknown")
        self.assertIsNone(weekend["trust"]["verified_executable"])
        self.assertIn("post-close refresh", " ".join(weekend["trust"]["reasons"]))
        later = analyze_contract.public_view(receipt, now="2026-12-28T22:00:00+00:00")
        self.assertEqual(later["trust"]["status"], "blocked")
        self.assertEqual(receipt, original)

    def test_intraday_receipt_is_not_certified_as_a_completed_close_later(self):
        receipt = self.refresh(compute=self.enter())["decision_receipt"]
        during = analyze_contract.public_view(receipt, now="2026-12-24T17:30:00+00:00")
        self.assertEqual(during["trust"]["status"], "trusted")
        closed = analyze_contract.public_view(receipt, now="2026-12-24T18:00:00+00:00")
        self.assertEqual(closed["trust"]["status"], "unknown")
        self.assertEqual(closed["trust"]["original_action"], "enter_now")
        finalized = self.refresh(when="2026-12-24T18:01:00+00:00", compute=self.enter())["decision_receipt"]
        weekend = analyze_contract.public_view(finalized, now="2026-12-27T15:00:00+00:00")
        self.assertEqual(weekend["trust"]["status"], "trusted")

    def test_current_session_bar_observed_before_open_is_not_verified(self):
        receipt = self.refresh(when="2026-12-24T13:00:00+00:00", compute=self.enter())["decision_receipt"]
        metadata = receipt["analyze_contract"]
        self.assertEqual(metadata["provenance"]["ticker"]["bar_state"], "unknown")
        self.assertEqual(metadata["trust"]["status"], "unknown")

    def test_download_crossing_close_does_not_claim_completed_bar(self):
        bar = analyze_contract.series_provenance(
            "DEMO", self.stock,
            download_started_at="2026-12-24T17:59:59+00:00",
            downloaded_at="2026-12-24T18:00:01+00:00",
        )
        self.assertEqual(bar["bar_state"], "unfinished")

    def test_legacy_missing_trust_is_unknown_and_recommendation_remains_visible(self):
        for trust in (None, {}, {"status": "unknown"}, {"executable": True}):
            with self.subTest(trust=trust):
                receipt = {"receipt_id": "synthetic", "ticker": "DEMO", "action": "enter_now",
                           "engine_version": "rules-test", "entry_size": None}
                if trust is not None:
                    receipt["data_trust"] = trust
                original = copy.deepcopy(receipt)
                page = public_contract.analyze_page_payload("DEMO", rule={"decision_receipt": receipt})
                payload = public_contract.decision_payload(receipt, analyze_page=page)
                view = payload["analyze_contract"]
                self.assertEqual(view["trust"]["status"], "unknown")
                self.assertIsNone(view["trust"]["verified_executable"])
                self.assertEqual(view["trust"]["presentation"], "informational")
                self.assertEqual(payload["decision"]["action"], "enter_now")
                self.assertEqual(page["hero"]["action"], "enter_now")
                self.assertEqual(page["hero"]["size_now"], "Unspecified")
                self.assertIsNone(view["provenance"])
                self.assertTrue(any("informational" in item for item in page["why_action"]["items"]))
                # Compatibility only: the legacy boolean is deliberately retained.
                self.assertTrue(payload["executable"])
                self.assertEqual(receipt, original)

    def test_explicit_legacy_trusted_and_blocked_states(self):
        trusted = public_contract.decision_payload({
            "action": "watch", "data_trust": {"status": "trusted", "executable": True}})
        self.assertEqual(trusted["analyze_contract"]["trust"]["status"], "trusted")
        blocked = public_contract.decision_payload({
            "action": "enter_now", "data_trust": {"status": "blocked", "executable": False}})
        self.assertEqual(blocked["analyze_contract"]["trust"]["status"], "blocked")
        self.assertFalse(blocked["executable"])

    def test_public_metadata_excludes_unlisted_fields(self):
        receipt = self.refresh(compute=self.enter())["decision_receipt"]
        receipt["analyze_contract"]["private_note"] = "private"
        receipt["analyze_contract"]["provenance"]["ticker"]["holdings"] = ["private"]
        payload = public_contract.decision_payload(receipt)
        self.assertNotIn("private", json.dumps(payload["analyze_contract"]))
        self.assertNotIn("analyze_contract", payload["decision"])

    def test_specified_and_waiting_sizes_are_preserved(self):
        for action, size, expected in (
            ("accumulate", "starter", "starter"),
            ("watch", None, "0% — wait for an actionable call"),
            ("hold_off", None, "0% — wait for an actionable call"),
            ("avoid", "none", "none"),
            ("enter_now", "", "Unspecified"),
        ):
            with self.subTest(action=action, size=size):
                page = public_contract.analyze_page_payload(
                    "DEMO", rule={"decision_receipt": {"action": action, "entry_size": size}})
                self.assertEqual(page["hero"]["size_now"], expected)

    def test_portfolio_fallback_is_labeled_without_changing_allocation(self):
        args = dict(account_size=100000, risk_per_trade=.01, max_position_pct=.25)
        missing = portfolio_context.portfolio_recommendation(
            "DEMO", {"action": "enter_now", "price": 100, "stop": 90}, {}, {}, {}, **args)
        starter = portfolio_context.portfolio_recommendation(
            "DEMO", {"action": "enter_now", "entry_size": "starter", "price": 100, "stop": 90}, {}, {}, {}, **args)
        self.assertEqual(missing["incremental_weight_pct"], 6.25)
        self.assertEqual(missing["incremental_weight_pct"], starter["incremental_weight_pct"])
        self.assertEqual(missing["label"], starter["label"])
        self.assertEqual(missing["sizing_source"], "portfolio_starter_fallback")
        self.assertIn("Portfolio policy fallback", missing["reason"])
        self.assertEqual(starter["sizing_source"], "advisory_size")

    def test_completed_close_replay_excludes_unfinished_and_future_bars(self):
        cutoff = "2026-12-24T17:00:00+00:00"
        result = adapter.replay_completed_close("DEMO", self.stock, self.bench, as_of=cutoff)
        expected = adapter.compute_state(self.stock.iloc[:-1], self.bench.iloc[:-1])
        self.assertEqual(result["state"]["action"], expected["action"])
        self.assertEqual(result["state"]["price"], float(self.stock["Close"].iloc[-2]))
        receipt = result["receipt"]
        self.assertEqual(receipt["source"], "historical_reconstruction")
        meta = receipt["analyze_contract"]
        self.assertEqual(meta["clock"], "completed_close_v1")
        self.assertEqual(meta["provenance"]["ticker"]["session"], "2026-12-23")
        self.assertEqual(meta["provenance"]["ticker"]["bar_state"], "completed")
        self.assertIsNone(meta["provenance"]["ticker"]["downloaded_at"])
        self.assertEqual(meta["trust"]["status"], "unknown")

        changed = self.stock.copy()
        changed.iloc[-1] = changed.iloc[-1] * 3
        again = adapter.replay_completed_close("DEMO", changed, self.bench, as_of=cutoff)
        for field in ("action", "price", "entry_size", "trigger", "invalidation", "analyze_contract"):
            self.assertEqual(receipt[field], again["receipt"][field], field)

        closed = adapter.replay_completed_close(
            "DEMO", self.stock, self.bench, as_of="2026-12-24T18:00:00+00:00")
        self.assertEqual(closed["receipt"]["analyze_contract"]["provenance"]["ticker"]["session"], "2026-12-24")

    def test_replay_and_hosted_receipt_share_decision_fields(self):
        hosted = self.refresh(when="2026-12-24T18:30:00+00:00")["decision_receipt"]
        replay = adapter.replay_completed_close(
            "DEMO", self.stock, self.bench, as_of="2026-12-24T18:30:00+00:00")["receipt"]
        for field in ("action", "price", "entry_size", "trigger", "invalidation",
                      "setup_score", "market_regime", "top_factors", "invariant_issues"):
            self.assertEqual(hosted[field], replay[field], field)

    def test_replay_requires_aware_cutoff(self):
        for cutoff in (None, "2026-12-24T18:00:00"):
            with self.subTest(cutoff=cutoff), self.assertRaises(ValueError):
                adapter.replay_completed_close("DEMO", self.stock, self.bench, as_of=cutoff)

    def test_reference_relative_strength_remains_positional(self):
        stock = self.stock.iloc[-60:].copy()
        bench = self.bench.iloc[-60:].copy()
        shifted = bench.copy()
        shifted.index = shifted.index - pd.Timedelta(days=100)
        self.assertEqual(tactical.relative_strength(stock, bench), tactical.relative_strength(stock, shifted))
        result = adapter.compute_state(self.stock, self.bench)
        self.assertEqual(result["rs"], tactical.relative_strength(self.stock, self.bench))

    def test_crypto_daily_bar_uses_utc(self):
        frame = self.stock.iloc[-2:].copy()
        frame.index = pd.to_datetime(["2026-12-26", "2026-12-27"], utc=True)
        bar = analyze_contract.series_provenance(
            "BTC-USD", frame, downloaded_at="2026-12-27T12:00:00+00:00")
        self.assertEqual(bar["calendar"], "crypto_utc")
        self.assertEqual(bar["bar_state"], "unfinished")

    def test_schema_fixture_and_api_packaging(self):
        import yaml
        root = Path(__file__).resolve().parents[1]
        spec = yaml.safe_load((root / "contracts/openapi.yaml").read_text())
        schemas = spec["components"]["schemas"]
        self.assertIn("analyze_contract", schemas["DecisionResponse"]["properties"])
        fixture = json.loads((root / "contracts/examples/decision.json").read_text())
        self.assertEqual(fixture["analyze_contract"], analyze_contract.public_view(fixture["decision"]))
        copied = set()
        for line in (root / "Dockerfile.api").read_text().splitlines():
            if line.startswith("COPY "):
                copied.update(line.split()[1:-1])
        self.assertIn("analyze_contract.py", copied)
        self.assertIn("public_contract.py", copied)
        self.assertIn("portfolio_context.py", copied)
        # The API serializes saved metadata without importing the worker adapter.
        for name in ("analyze_contract.py", "analyze_decision_adapter.py", "data_trust.py"):
            self.assertTrue((root / name).is_file(), name)
        for workflow in (root / ".github/workflows/desk-worker.yml", root / "desk-worker.yml"):
            content = workflow.read_text()
            self.assertIn("actions/checkout@v4", content)
            self.assertNotIn("sparse-checkout", content)


if __name__ == "__main__":
    unittest.main()
