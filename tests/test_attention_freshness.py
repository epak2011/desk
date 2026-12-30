from datetime import datetime, timedelta, timezone

import api_repository
import attention_engine
import canonical_alerts


def bar(stamp):
    when = datetime.fromisoformat(stamp)
    return {"date": canonical_alerts._expected_session(when).isoformat(), "retrieved_at": stamp}


def events(age, action="enter_now", profile=None, changes=(), trust=None, holdings=None):
    receipt = {"action": action, "price": 100, "captured_at": (datetime.now(timezone.utc) - age).isoformat(),
               "invalidation": {"price": 90}, "change_summary": list(changes), "data_trust": trust or {}}
    receipt["input_snapshot"] = {"source_as_of": receipt["captured_at"]}
    markets = {"DEMO": {"price": 100, "source_bar": bar(receipt["captured_at"]), "security_profile": profile or {}}}
    return {e["kind"] for e in api_repository._attention_events(
        ["DEMO"], rules={"DEMO": {"decision_receipt": receipt}}, markets=markets, holdings=holdings or {})}


def test_old_receipt_does_not_raise_actionable_alerts():
    assert events(timedelta(days=30)) == set()
    assert events(timedelta(days=30), action="avoid", holdings={"DEMO": {}}) == set()


def test_current_receipt_still_raises_alerts():
    assert "trigger_fired" in events(timedelta(minutes=1))


def test_recent_action_change_and_earnings_are_reported():
    tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()
    kinds = events(timedelta(minutes=1), action="watch", profile={"earnings_date": tomorrow},
                   changes=["Action changed from hold off to watch."])
    assert {"action_change", "earnings"} <= kinds


def test_blocked_data_only_reports_the_block():
    rows = [{"ticker": "DEMO", "action": "enter_now", "price": 80, "invalidation_price": 90,
             "receipt": {"data_trust": {"status": "blocked", "blocked_reasons": ["stale"]}}}]
    kinds = {e["kind"] for e in attention_engine.build_attention_events(rows)}
    assert kinds == {"data_blocked"}


def test_old_worker_trigger_is_not_reported_as_new():
    receipt = {"action": "enter_now", "price": 100, "captured_at": datetime.now(timezone.utc).isoformat(),
               "invalidation": {"price": 90}, "trigger": {"text": "prior breakout already fired"}}
    receipt["input_snapshot"] = {"source_as_of": receipt["captured_at"]}
    rule = {"decision_receipt": receipt, "trigger_fired": True,
            "trigger": {"fired": True, "sessions_ago": 8, "fired_reason": "Prior breakout fired 8 sessions ago."}}
    rows = api_repository._attention_events(["DEMO"], rules={"DEMO": rule}, markets={}, holdings={})
    assert "trigger_fired" not in {row["kind"] for row in rows}
