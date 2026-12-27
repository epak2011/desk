"""Lock current hosted Analyze source defaults. These tests do not change policy."""

from __future__ import annotations

import inspect
from contextlib import ExitStack
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

import api_repository
import decision_contract
import portfolio_context
import public_contract
import tactical
import worker


ROOT = Path(__file__).resolve().parents[1]


def _history(closes, *, start="2024-01-02"):
    dates = pd.bdate_range(start, periods=len(closes))
    close = pd.Series(closes, index=dates, dtype=float)
    return pd.DataFrame(
        {
            "Open": close,
            "High": close * 1.01,
            "Low": close * 0.99,
            "Close": close,
            "Volume": 1_000_000.0,
        },
        index=dates,
    )


class HostedAnalyzeContractTests(unittest.TestCase):
    def test_worker_and_api_do_not_run_streamlit_finalizer(self):
        worker_source = (ROOT / "worker.py").read_text()
        api_source = inspect.getsource(api_repository.decision)
        for name in (
            "finalize_rule_action_for_ticker",
            "apply_decision_matrix_overlay",
            "apply_accumulation_override",
            "apply_earnings_event_gate",
        ):
            self.assertNotIn(name, worker_source)
            self.assertNotIn(name, api_source)
        self.assertNotIn("tactical.compute", api_source)

    def test_compute_leaves_entry_size_unset(self):
        closes = [100 + n * 0.4 for n in range(220)]
        state = tactical.compute(_history(closes), _history([100 + n * 0.2 for n in range(220)]))
        self.assertIsNotNone(state)
        self.assertNotIn("entry_size", state)

    def test_overlay_does_not_invent_size_without_extension_warning(self):
        state = tactical.apply_extension_execution_overlay({"action": "enter_now", "price": 100})
        self.assertEqual(state["action"], "enter_now")
        self.assertNotIn("entry_size", state)

    def test_receipt_copies_missing_size_and_empty_trust(self):
        receipt = decision_contract.build_decision_receipt(
            "DEMO",
            {"action": "enter_now", "price": 100, "entry": 100, "stop": 94},
            engine_version="rules-2026.08-d",
        )
        self.assertIsNone(receipt["entry_size"])
        self.assertEqual(receipt["data_trust"], {})
        self.assertIn("entry_size_missing", receipt["invariant_issues"])

    def test_public_contract_treats_missing_executable_as_true(self):
        payload = public_contract.decision_payload(
            {"ticker": "DEMO", "action": "enter_now", "captured_at": "2026-12-24T15:00:00+00:00"}
        )
        self.assertTrue(payload["executable"])
        empty_trust = public_contract.decision_payload(
            {
                "ticker": "DEMO",
                "action": "enter_now",
                "captured_at": "2026-12-24T15:00:00+00:00",
                "data_trust": {},
            }
        )
        self.assertTrue(empty_trust["executable"])

    def test_analyze_enter_with_missing_size_stays_blank(self):
        payload = public_contract.analyze_page_payload(
            "DEMO",
            rule={
                "action": "enter_now",
                "price": 100,
                "decision_receipt": {
                    "action": "enter_now",
                    "entry_size": None,
                    "trigger": {"text": "Enter while the setup holds.", "price": 100},
                    "invalidation": {"text": "Invalid below $94.", "price": 94},
                },
            },
        )
        self.assertIsNone(payload["hero"]["size_now"])
        self.assertIsNone(payload["execution_plan"]["size"])

    def test_portfolio_missing_size_defaults_to_starter(self):
        missing = portfolio_context.portfolio_recommendation(
            "DEMO",
            {"action": "enter_now", "price": 100, "stop": 90},
            {},
            {},
            {"DEMO": "Technology"},
            account_size=100000,
            risk_per_trade=0.01,
            max_position_pct=0.25,
        )
        starter = portfolio_context.portfolio_recommendation(
            "DEMO",
            {"action": "enter_now", "entry_size": "starter", "price": 100, "stop": 90},
            {},
            {},
            {"DEMO": "Technology"},
            account_size=100000,
            risk_per_trade=0.01,
            max_position_pct=0.25,
        )
        self.assertEqual(missing["incremental_weight_pct"], starter["incremental_weight_pct"])
        self.assertGreater(missing["incremental_weight_pct"], 0)

    def test_compute_uses_last_downloaded_close_including_latest_bar(self):
        closes = [100 + n * 0.3 for n in range(80)]
        closes[-1] = 140.0
        state = tactical.compute(_history(closes), _history([100 + n * 0.1 for n in range(80)]))
        self.assertEqual(state["price"], 140.0)

    def test_relative_strength_uses_positional_closes_not_aligned_dates(self):
        ticker = _history([100, 110, 120], start="2024-01-02")
        bench = _history([100, 100, 100], start="2024-02-01")
        self.assertEqual(tactical.relative_strength(ticker, bench), 1.2)

    def test_shadow_hold_excludes_today_while_compute_does_not(self):
        history = _history([100, 101, 102], start="2026-10-12")
        held = tactical.shadow_entry_confirmation(
            history,
            {"levels": {"buy_above": 100}},
            True,
            as_of="2026-10-14",
        )
        self.assertTrue(held["entry_level_held"])
        later = history.copy()
        later.loc[pd.Timestamp("2026-10-14")] = {
            "Open": 90.0,
            "High": 91.0,
            "Low": 89.0,
            "Close": 90.0,
            "Volume": 1_000_000.0,
        }
        still_held = tactical.shadow_entry_confirmation(
            later,
            {"levels": {"buy_above": 100}},
            True,
            as_of="2026-10-14",
        )
        self.assertTrue(still_held["entry_level_held"])

    def _refresh_with_saved_output(self, compute=None):
        frame = _history([100 + n * 0.35 for n in range(220)])
        bench = _history([100 + n * 0.15 for n in range(220)])
        with ExitStack() as stack:
            stack.enter_context(patch("worker.auto_log_rule_decision", return_value=False))
            stack.enter_context(patch("worker._capture_entry_event", return_value=({"status": "unavailable"}, {"eligible": False})))
            stack.enter_context(patch("worker._quote_meta", return_value={"company_name": "Demo Inc."}))
            stack.enter_context(patch("worker.backend.read_json_table", return_value={}))
            upsert = stack.enter_context(patch("worker.backend.upsert_json_table"))
            stack.enter_context(patch("worker._download_benchmark", return_value=bench))
            stack.enter_context(patch("worker._download_history", return_value=frame))
            overlay = stack.enter_context(patch(
                "worker.tactical.apply_extension_execution_overlay",
                wraps=tactical.apply_extension_execution_overlay,
            ))
            if compute is not None:
                stack.enter_context(patch("worker.tactical.compute", return_value=compute))
            result = worker.refresh_market_snapshot("DEMO")
            overlay.assert_called_once()
        writes = [call for call in upsert.call_args_list if call.args[0] == "rule_outputs"]
        self.assertEqual(len(writes), 1)
        return result, writes[0].args[3]

    def test_refresh_market_snapshot_receipt_omits_trust_and_ordinary_size(self):
        price = 100 + 219 * 0.35
        result, saved = self._refresh_with_saved_output({
            "action": "enter_now",
            "price": price,
            "entry": price,
            "stop": price * 0.94,
            "ma20": price,
            "ma50": price,
            "ma200": price,
            "rsi14": 55,
            "setup_score": 9.0,
            "reward_risk": 2.0,
            "trigger": {
                "summary": "Enter above the fixture level.",
                "levels": {"buy_above": price, "abort_below": price * 0.94},
            },
        })
        receipt = saved["decision_receipt"]
        self.assertEqual(result["action"], "enter_now")
        self.assertEqual(saved["action"], "enter_now")
        self.assertEqual(receipt["action"], "enter_now")
        self.assertFalse(saved.get("extension_overlay_applied"))
        self.assertNotIn("entry_size", saved)
        self.assertIsNone(receipt["entry_size"])
        self.assertEqual(receipt["invariant_issues"], ["entry_size_missing"])
        self.assertEqual(receipt["data_trust"], {})
        self.assertTrue(saved["decision_consistency"]["ok"])
        payload = public_contract.analyze_page_payload("DEMO", rule=saved)
        self.assertEqual(payload["hero"]["action"], "enter_now")
        self.assertIsNone(payload["hero"]["size_now"])

    def test_refresh_market_snapshot_real_compute_watch_characterization(self):
        result, saved = self._refresh_with_saved_output()
        receipt = saved["decision_receipt"]
        self.assertEqual(result["action"], "watch")
        self.assertEqual(saved["action"], "watch")
        self.assertEqual(receipt["action"], "watch")
        self.assertIsNone(receipt["entry_size"])
        self.assertEqual(receipt["data_trust"], {})


if __name__ == "__main__":
    unittest.main()
