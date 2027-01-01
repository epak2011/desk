import ast
import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd
import pytest

import api_repository
import attention_engine
import backend_layer
import canonical_alerts
import data_trust
import date_aligned_rs
import decision_contract
import missing_history
import public_contract
import tactical
import worker

ROOT = Path(missing_history.__file__).parent
BOUNDARIES = [199, 200, 249, 250]
PATHS = ["refresh_market_snapshot", "_fresh_tactical_state"]
LAST = canonical_alerts._expected_session(datetime.now(timezone.utc))


def frame(n, drift=0.002):
    steps = np.arange(n)
    close = 100 * (1 + drift) ** steps * (1 + 0.02 * np.sin(steps / 5))
    return pd.DataFrame({"Open": close, "High": close * 1.02, "Low": close * 0.98, "Close": close, "Volume": 1e6},
                        index=pd.bdate_range(end=LAST, periods=n))


BENCH = frame(400, 0.0005)
OLD_REPORT = {"_worker_generated_at": datetime.now(timezone.utc).isoformat(),
              "dossier": {"_source": "claude", "dossier": "OLD-ADVICE buy now",
                          "bullets": {"thesis": "OLD-ADVICE thesis"}, "tactical_call": {"action": "enter_now"}}}


def assert_withheld(state):
    assert state["action"] == "insufficient_history"
    for key in ("ma200", "trigger", "setup_score", "entry", "stop", "t1", "t2", "reward_risk", "entry_size"):
        assert state[key] is None, key
    assert state["trigger_fired"] is False and state["is_accumulation_eligible"] is False


def test_legacy_engine_substitutes_price_for_ma200():
    legacy = tactical.compute(frame(120), BENCH)
    assert legacy["ma200"] == legacy["price"]
    assert data_trust.assess_decision_data(legacy)["executable"] is True


@pytest.mark.parametrize("bars", [1, 10, 49, 120, 199])
def test_short_history_withholds_decision_and_keeps_context(bars):
    stock = frame(bars)
    state = missing_history.compute(stock, BENCH)
    assert_withheld(state)
    history = state["history"]
    assert (history["status"], history["label"], history["available_bars"], history["required_bars"]) == (
        "insufficient", "Not enough price history", bars, 200)
    assert history["missing"] == ["ma200"] and history["ma200_slope_status"] == "unavailable"
    assert history["first_bar"] == stock.index[0].date().isoformat()
    assert state["price"] == pytest.approx(stock.Close.iloc[-1])
    assert state["ma100"] == (pytest.approx(stock.Close.iloc[-100:].mean()) if bars >= 100 else None)
    assert (state["rs"] is not None) == (bars >= 60)


@pytest.mark.parametrize("bars", [200, 249, 250])
def test_complete_history_keeps_aligned_engine_policy(bars):
    stock = frame(bars)
    expected = date_aligned_rs.compute(stock, BENCH)
    state = missing_history.compute(stock, BENCH)
    history = state.pop("history")
    assert json.dumps(state, default=str, sort_keys=True) == json.dumps(expected, default=str, sort_keys=True)
    assert history["status"] == "complete" and history["available_bars"] == bars
    if bars < 250:
        assert history["ma200_slope_status"] == "unavailable" and history["ma200_slope"] is None
    else:
        assert history["ma200_slope_status"] == "available"
        assert history["ma200_slope"] == pytest.approx(tactical._ma_slope(stock.Close, 200, 50))


def test_guard_composes_with_alignment_rules():
    assert missing_history.compute(frame(250), None) is None
    assert missing_history.compute(frame(199), None) is None
    assert missing_history.compute(frame(250), BENCH.iloc[:-65]) is None
    state = missing_history.compute(frame(199), BENCH.iloc[:-65])
    assert_withheld(state)
    assert state["rs"] is None and state["market_regime"] == "unknown"


def test_short_history_follows_carry_and_date_rules():
    sessions = pd.DatetimeIndex(date_aligned_rs._sessions())
    days = sessions[sessions <= pd.Timestamp(LAST)][-400:]
    bench, stock = BENCH.set_axis(days), frame(199).set_axis(days[-199:])
    assert missing_history.compute(stock, bench.iloc[:-1])["rs"] is not None
    state = missing_history.compute(stock, bench.iloc[:-2])
    assert_withheld(state)
    assert state["rs"] is None and state["market_regime"] == "unknown"
    assert missing_history.compute(pd.concat([stock, stock.iloc[-1:]]), bench) is None
    assert missing_history.compute(stock.iloc[::-1], bench) is None
    assert missing_history.compute(stock.reset_index(drop=True), bench) is None


def tamper(state):
    return {**state, "action": "enter_now", "setup_score": 9.5, "entry": 100, "stop": 90, "t1": 120,
            "entry_size": "full", "trigger_fired": True, "reward_risk": 3,
            "trigger": {"levels": {"buy_above": 100, "abort_below": 90}, "fired": True}}


def refresh(path, bars, *, promote=False, previous=None):
    store = {"rule_outputs": {"DEMO": previous} if previous else {}, "market_snapshots": {}}

    def save(table, _key, ticker, payload, **_):
        store.setdefault(table, {})[ticker] = json.loads(backend_layer.json_dumps(payload))

    overlay = (lambda s: tamper(s)) if promote else tactical.apply_extension_execution_overlay
    with mock.patch.object(worker, "_download_history", return_value=frame(bars)), \
            mock.patch.object(worker, "_download_benchmark", return_value=BENCH), \
            mock.patch.object(worker.tactical, "apply_extension_execution_overlay", side_effect=overlay), \
            mock.patch.object(worker, "_quote_meta", return_value={"company_name": "Demo Corp"}), \
            mock.patch.object(worker, "_capture_entry_event", return_value=({}, {})) as capture, \
            mock.patch.object(worker.backend, "recent_auto_rule_decision_exists", return_value=True), \
            mock.patch.object(worker.backend, "read_json_table", side_effect=lambda t, k=None, **_: store.get(t, {})), \
            mock.patch.object(worker.backend, "upsert_json_table", side_effect=save):
        getattr(worker, path)("DEMO")
    store["captured"] = capture.called
    return store


@lru_cache
def saved(bars, path=PATHS[0]):
    return refresh(path, bars)


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("bars", BOUNDARIES)
def test_worker_paths(path, bars):
    store = saved(bars, path)
    rule = store["rule_outputs"]["DEMO"]
    receipt = rule["decision_receipt"]
    assert receipt["engine_version"] == "rules-2026.12-b"
    assert receipt["history"] == rule["history"] and receipt["history"]["available_bars"] == bars
    assert rule["decision_consistency"]["ok"]
    assert receipt["source_bar"] == store["market_snapshots"]["DEMO"]["source_bar"]
    assert receipt["source_bar"]["date"] == receipt["history"]["last_bar"] == LAST.isoformat()
    assert canonical_alerts.needs_collection(["DEMO"], rules=store["rule_outputs"],
                                             markets=store["market_snapshots"]) == {}
    if bars < 200:
        assert_withheld(rule)
        assert receipt["data_trust"]["executable"] is False
        assert rule["shadow_evaluations"] == [] and not store["captured"]
        assert store["market_snapshots"]["DEMO"]["ma200"] is None
    else:
        assert receipt["action"] in worker.RULE_AUTOLOG_ACTIONS and store["captured"]


@pytest.mark.parametrize("path", PATHS)
def test_worker_overlay_cannot_promote(path):
    previous = {"decision_receipt": {"action": "watch", "trigger": {"price": 100}}}
    rule = refresh(path, 199, promote=True, previous=previous)["rule_outputs"]["DEMO"]
    assert_withheld(rule)
    assert rule["decision_receipt"]["change_summary"] == []


def test_research_is_not_generated_without_history():
    rule = saved(199)["rule_outputs"]["DEMO"]
    budget = {"allowed": True, "remaining": 5, "cooldown_tickers": []}
    with mock.patch.object(worker, "_api_key", return_value="key"), \
            mock.patch.object(worker.backend, "reserve_research_generation", return_value=budget), \
            mock.patch.object(worker, "_fresh_tactical_state", return_value=(rule, {})), \
            mock.patch.object(worker, "get_pm_view") as pm, \
            mock.patch.object(worker.backend, "enabled_watchlist_tickers", return_value=["DEMO"]), \
            mock.patch.object(worker.backend, "research_retry_states", return_value={}), \
            mock.patch.object(worker.backend, "read_json_table_many",
                              side_effect=lambda t, *a, **k: saved(199).get(t, {})), \
            mock.patch.object(worker.backend, "enqueue_job") as enqueue:
        assert worker.refresh_full_report("DEMO")["reason"] == "insufficient_history"
        assert worker.queue_stale_research_refresh()["tickers"] == []
    pm.assert_not_called()
    enqueue.assert_not_called()


@contextmanager
def api(store):
    state = {"watchlist": ["DEMO"], "holdings": {"DEMO": {"shares": 10, "entry_price": 90}},
             "account_size": 50000, "_revision": "r"}
    with mock.patch.object(api_repository, "_workspace_state", return_value=state), \
            mock.patch.object(backend_layer, "read_json_table", side_effect=lambda t, k=None, **_: store.get(t, {})), \
            mock.patch.object(backend_layer, "read_json_table_many", side_effect=lambda t, *a, **k: store.get(t, {})):
        yield


@pytest.mark.parametrize("bars", BOUNDARIES)
def test_api_contract(bars):
    store = {**saved(bars), "research_reports": {"DEMO": OLD_REPORT}}
    with api(store):
        payload = api_repository.decision("DEMO")
        item = api_repository.watchlist("user")["items"][0]
        position = api_repository.position_assessment("DEMO", "user")
        portfolio = api_repository.portfolio("user")["workspace"]["position_decisions"][0]
        events = api_repository.attention("user")
    page, receipt = payload["analyze_page"], payload["decision"]
    for history in (receipt["history"], page["history"], item["history"]):
        assert history["available_bars"] == bars and history["required_bars"] == 200
        assert history["ma200_slope_status"] == ("available" if bars >= 250 else "unavailable")
    rows = {row["key"]: row for row in page["technical_picture"]}
    assert ("ma200_slope" in rows) == (200 <= bars < 250)
    if bars >= 200:
        assert receipt["action"] == item["action"] == store["rule_outputs"]["DEMO"]["action"]
        assert position["status"] != "insufficient_history"
        return
    assert payload["executable"] is False
    assert receipt["action"] == item["action"] == page["hero"]["action"] == "insufficient_history"
    assert page["hero"]["action_label"] == "Not enough price history"
    assert receipt["price"] and item["price"] and page["technical_evidence"]["ma50"]
    assert page["technical_evidence"]["ma200"] is None and rows["trend"]["status"] == "Unavailable"
    assert receipt["setup_score"] is None and receipt["trigger"]["price"] is None
    assert receipt["invalidation"]["price"] is None and receipt["entry_size"] is None
    assert all(item[k] is None for k in ("trigger_price", "invalidation_price", "setup_score", "reward_risk"))
    assert all(page["execution_plan"][k] is None for k in ("entry", "stop", "target_1", "target_2", "size"))
    assert page["decision_evidence"]["setup_quality"]["score"] is None
    assert "OLD-ADVICE" not in json.dumps(payload)
    assert payload["research"]["refresh_required"] is False
    assert position["status"] == "insufficient_history" and position["assessment"] is None
    assert portfolio["label"] == "Not enough price history" and portfolio["suggested_weight_pct"] == 0
    assert "data_blocked" not in json.dumps(events)


def promoted_store():
    store = json.loads(json.dumps({k: v for k, v in saved(199).items() if k != "captured"}))
    rule = tamper(store["rule_outputs"]["DEMO"])
    rule["decision_receipt"].update(action="enter_now", setup_score=9.5, entry_size="full",
                                    trigger={"text": "Buy", "price": 100}, invalidation={"text": "Sell", "price": 1e6},
                                    data_trust={"status": "trusted", "executable": True},
                                    change_summary=["Action changed from watch to enter now."])
    store["rule_outputs"]["DEMO"] = rule
    return store


def test_api_and_alerts_reject_promoted_saved_rows():
    store = promoted_store()
    with api(store):
        payload = api_repository.decision("DEMO")
        item = api_repository.watchlist("user")["items"][0]
    assert payload["executable"] is False and payload["decision"]["action"] == "insufficient_history"
    assert item["action"] == "insufficient_history" and item["trigger_price"] is None
    direct = public_contract.decision_payload(store["rule_outputs"]["DEMO"]["decision_receipt"])
    assert direct["executable"] is False and direct["decision"]["setup_score"] is None
    events = canonical_alerts.events(["DEMO"], rules=store["rule_outputs"], markets=store["market_snapshots"],
                                     holdings=["DEMO"])
    assert events == []


def test_alerts_keep_earnings_only():
    store = json.loads(json.dumps({k: v for k, v in saved(199).items() if k != "captured"}))
    day = (datetime.now(timezone.utc) + timedelta(days=3)).date().isoformat()
    store["market_snapshots"]["DEMO"]["security_profile"]["earnings_date"] = day
    events = canonical_alerts.events(["DEMO"], rules=store["rule_outputs"], markets=store["market_snapshots"],
                                     holdings=["DEMO"])
    assert [e["kind"] for e in events] == ["earnings"]
    assert attention_engine.build_attention_events([{"ticker": "DEMO", "action": "insufficient_history",
                                                     "trigger_status": "now", "market_fresh": True}]) == []


def test_rows_saved_before_this_version_are_unchanged():
    receipt = decision_contract.build_decision_receipt("DEMO", {"action": "watch", "price": 100}, engine_version="old")
    assert "history" not in public_contract.decision_payload(receipt)["decision"]
    assert "history" not in public_contract.analyze_page_payload("DEMO", rule={"decision_receipt": receipt})


class Session(dict):
    __getattr__ = dict.__getitem__


@lru_cache
def app_functions():
    names = {"finalize_rule_action_for_ticker", "apply_decision_matrix_overlay", "apply_earnings_event_gate",
             "build_trigger_monitor", "_market_snapshot_from_t_state", "_market_snapshot_from_backend_payloads",
             "_backend_payload_age", "merge_ticker_snapshot", "ticker_snapshot", "current_final_action",
             "canonical_action_for_ticker", "remember_sidebar_ticker_snapshot", "normalize_action_key",
             "sidebar_action_hint", "_ticker_key", "_slim_dict", "_num_or_none", "position_management_read",
             "build_trigger_monitor_rows", "render_missing_history"}
    tree = ast.parse((ROOT / "app.py").read_text())
    return compile(ast.Module([n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names], []),
                   "app.py", "exec")


def legacy_app():
    st = mock.MagicMock()
    st.session_state = Session(store={
        "final_action_cache": {"DEMO": {"action": "enter_now", "source": "rule"}},
        "watchlist_sidebar_cache": {"DEMO": {"last": 100, "action": "enter_now", "stop": 90}},
        "decisions_log": [{"ticker": "DEMO", "rule_action": "enter_now"}],
        "dossier_cache": {"DEMO": {"result": {"tactical_call": {"action": "enter_now"}}}},
    }, current_ticker="DEMO")
    scope = {"st": st, "datetime": datetime, "timedelta": timedelta, "missing_history": missing_history,
             "data_trust": data_trust, "decision_contract": decision_contract,
             "RULE_ENGINE_VERSION": "rules-2026.12-b", "format_market_data_age": lambda h: ("now", "fresh"),
             "active_position_tickers": lambda: {"DEMO"}, "save_store": lambda s: None}
    exec(app_functions(), scope)
    return scope


@pytest.mark.parametrize("promote", [False, True])
def test_legacy_finalizers_cannot_promote(promote):
    app = legacy_app()
    state = missing_history.compute(frame(199), BENCH)
    state = tamper(state) if promote else state
    final, changed = app["finalize_rule_action_for_ticker"]("DEMO", state, {"earnings_days": 3}, "A")
    assert changed is False
    for result in (final, app["apply_decision_matrix_overlay"](state, "A", 3),
                   app["apply_earnings_event_gate"](state, 3)):
        assert_withheld(result)
    assert app["position_management_read"]({"entry_price": 90}, final) is None


def test_legacy_surfaces_ignore_cached_actions():
    app = legacy_app()
    assert app["canonical_action_for_ticker"]("DEMO") == "enter_now"
    app["render_missing_history"]("DEMO", missing_history.compute(frame(199), BENCH), frame(199))
    app["merge_ticker_snapshot"]("DEMO", final_action={"action": "enter_now"})
    snapshot = app["ticker_snapshot"]("DEMO")
    assert app["canonical_action_for_ticker"]("DEMO") == ""
    assert app["current_final_action"](snapshot) == {}
    assert app["sidebar_action_hint"]("DEMO", {"action": "enter_now"}) == "insufficient_history"
    assert snapshot["market"]["stop"] is None and snapshot["pm"]["action"] is None
    assert snapshot["decision_receipt"]["history"]["available_bars"] == 199
    assert snapshot["decision_receipt"]["data_trust"]["executable"] is False
    assert app["build_trigger_monitor_rows"](["DEMO"]) == []
    assert "Not enough price history" in app["st"].subheader.call_args.args[0]


def test_legacy_hydration_keeps_guard():
    app = legacy_app()
    store = promoted_store()
    market = app["_market_snapshot_from_backend_payloads"](store["market_snapshots"]["DEMO"],
                                                           store["rule_outputs"]["DEMO"])
    assert market["action"] == "insufficient_history" and market["stop"] is None
    assert market["trigger_monitor"]["level"] is None


def test_every_live_call_site_uses_the_guard():
    for name in ("app.py", "worker.py"):
        source = (ROOT / name).read_text()
        assert "date_aligned_rs.compute(" not in source
        assert ("live_rules.compute(" if name == "worker.py" else "missing_history.compute(") in source
    assert "missing_history.compute(" in (ROOT / "live_rules.py").read_text()
    assert "missing_history.py" in (ROOT / "Dockerfile.api").read_text()


def test_published_contract_and_methodology_include_the_state():
    spec = (ROOT / "contracts" / "openapi.yaml").read_text()
    assert "enum: [enter_now, accumulate, watch, hold_off, avoid, insufficient_history]" in spec
    schema = spec.split("    PriceHistory:")[1].split("    Decision:")[0]
    assert all(f"        {field}:" in schema for field in missing_history.HISTORY_FIELDS)
    actions = {row["key"]: row for row in public_contract.methodology_payload()["actions"]}
    assert actions["insufficient_history"]["label"] == missing_history.LABEL


def test_company_facts_survive_without_trading_instructions():
    store = promoted_store()
    now = datetime.now(timezone.utc)
    store["market_snapshots"]["DEMO"]["security_profile"].update(
        long_business_summary="Demo Corp builds warehouse robots.", sector="Technology", industry="Robotics",
        market_cap=4.2e9, revenue_growth=0.31, earnings_growth=0.0, forward_pe=24.5, trailing_pe=30.0,
        peg=1.8, ev_ebitda=17.2, debt_to_equity=42.0, expected_eps=1.25,
        earnings_date=(now + timedelta(days=20)).isoformat())
    narrative = {"_source": "claude", "thesis": "OLD-ADVICE buy", "business": "OLD-ADVICE business",
                 "drivers": ["OLD-ADVICE"], "risks": ["OLD-ADVICE"], "valuation": "OLD-ADVICE",
                 "timing_watchpoint": "OLD-ADVICE", "quality": {"tier": "A", "rationale": "OLD-ADVICE"},
                 "deep_dive": {"business": "OLD-ADVICE", "valuation_metrics": "OLD-ADVICE"}}
    report = {"_worker_generated_at": now.isoformat(), "pm": narrative,
              "meta": {"forward_pe": 99.0, "gross_margins": 0.6},
              "dossier": {**narrative, "dossier": "OLD-ADVICE memo", "pm_narrative": "OLD-ADVICE",
                          "technical_narrative": "OLD-ADVICE", "bullets": {"thesis": "OLD-ADVICE"},
                          "tactical_call": {"action": "enter_now"}}}
    store.update(research_reports={"DEMO": report}, pm_memos={"DEMO": narrative})
    with api(store):
        payload = api_repository.decision("DEMO")
    page = payload["analyze_page"]
    context = page["company_context"]
    assert context["overview"] == payload["research"]["company_overview"] == "Demo Corp builds warehouse robots."
    assert context["fundamentals"] == {"revenue_growth": 0.31, "earnings_growth": 0.0, "gross_margins": 0.6,
                                       "trailing_pe": 30.0, "forward_pe": 24.5, "peg": 1.8, "ev_ebitda": 17.2,
                                       "debt_to_equity": 42.0}
    assert context["research_limit"] == missing_history.RESEARCH_LIMIT
    assert payload["security_profile"]["sector"] == "Technology"
    assert payload["security_profile"]["forward_pe"] == 24.5
    assert page["portfolio_manager"]["next_earnings"]["expected_eps"] == 1.25
    assert payload["research"]["status"] == "unavailable" and not payload["research"]["refresh_required"]
    assert "OLD-ADVICE" not in json.dumps(payload)
    assert payload["executable"] is False and page["hero"]["action"] == "insufficient_history"
    assert page["hero"]["entry_trigger"]["price"] is None and page["hero"]["size_now"] is None
    assert page["decision_evidence"]["setup_quality"]["score"] is None
    assert all(page["execution_plan"][k] is None for k in ("entry", "stop", "target_1", "target_2", "size"))

    del store["market_snapshots"]["DEMO"]["security_profile"]["long_business_summary"]
    with api(store):
        payload = api_repository.decision("DEMO")
    assert payload["analyze_page"]["company_context"]["overview"] is None
    assert payload["research"]["company_overview"] is None and "OLD-ADVICE" not in json.dumps(payload)
