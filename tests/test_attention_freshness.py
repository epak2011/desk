from datetime import datetime, timedelta, timezone

import api_repository
import attention_engine

NOW = datetime(2026, 12, 29, 16, 0, tzinfo=timezone.utc)  # Tuesday, 11:00 ET
SESSION = "2026-12-29"
OLD_SESSION = "2026-11-27"  # latest session 30 days before NOW


def events(age, action="enter_now", profile=None, changes=(), trust=None, holdings=None, session=SESSION):
    stamp = (NOW - age).isoformat()
    bar = {"date": session, "retrieved_at": stamp} if session else None
    receipt = {"action": action, "price": 100, "captured_at": stamp, "source_bar": bar,
               "invalidation": {"price": 90}, "change_summary": list(changes), "data_trust": trust or {}}
    markets = {"DEMO": {"price": 100, "source_bar": bar, "security_profile": profile or {}}}
    return {e["kind"] for e in api_repository._attention_events(
        ["DEMO"], rules={"DEMO": {"decision_receipt": receipt}}, markets=markets, holdings=holdings or {}, now=NOW)}


def test_old_receipt_does_not_raise_actionable_alerts():
    assert events(timedelta(days=30), session=OLD_SESSION) == set()
    assert events(timedelta(days=30), action="avoid", holdings={"DEMO": {}}, session=OLD_SESSION) == set()


def test_current_receipt_still_raises_alerts():
    assert "trigger_fired" in events(timedelta(minutes=1))
    assert "trigger_fired" not in events(timedelta(minutes=1), session=None)


def test_recent_action_change_and_earnings_are_reported():
    kinds = events(timedelta(minutes=1), action="watch", profile={"earnings_date": "2026-12-30"},
                   changes=["Action changed from hold off to watch."])
    assert {"action_change", "earnings"} <= kinds


def test_blocked_data_only_reports_the_block():
    rows = [{"ticker": "DEMO", "action": "enter_now", "price": 80, "invalidation_price": 90,
             "receipt": {"data_trust": {"status": "blocked", "blocked_reasons": ["stale"]}}}]
    kinds = {e["kind"] for e in attention_engine.build_attention_events(rows)}
    assert kinds == {"data_blocked"}


def test_old_worker_trigger_is_not_reported_as_new():
    receipt = {"action": "enter_now", "price": 100, "captured_at": NOW.isoformat(),
               "invalidation": {"price": 90}, "trigger": {"text": "prior breakout already fired"},
               "source_bar": {"date": SESSION, "retrieved_at": NOW.isoformat()}}
    rule = {"decision_receipt": receipt, "trigger_fired": True,
            "trigger": {"fired": True, "sessions_ago": 8, "fired_reason": "Prior breakout fired 8 sessions ago."}}
    rows = api_repository._attention_events(["DEMO"], rules={"DEMO": rule}, markets={}, holdings={}, now=NOW)
    assert "trigger_fired" not in {row["kind"] for row in rows}
