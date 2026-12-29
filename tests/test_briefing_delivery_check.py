from unittest import mock

import pytest

import send_market_briefing
import worker

SNAPSHOT = {"day": "2026-12-16", "snapshot_id": "fixture"}


def run(monkeypatch, drains, receipts, subscribers=1, args=()):
    monkeypatch.setattr("sys.argv", ["send_market_briefing.py", *args])
    monkeypatch.setenv("UNSUBSCRIBE_SECRET", "fixture")
    monkeypatch.setenv("MARKET_BRIEFING_ENABLED", "true")
    monkeypatch.setattr(worker.email_delivery, "config_from_env", lambda: mock.Mock(ready=True))
    monkeypatch.setattr(send_market_briefing.market_briefing, "briefing_due", lambda: True)
    monkeypatch.setattr(send_market_briefing.market_briefing, "catchup_due", lambda: True)
    monkeypatch.setattr(send_market_briefing, "prepared_snapshot", lambda w: SNAPSHOT)
    monkeypatch.setattr(worker, "refresh_market_regime_daily", lambda payload: SNAPSHOT)
    monkeypatch.setattr(worker, "queue_market_briefings",
                        lambda snapshot, catchup=False: {"queued": subscribers, "subscribers": subscribers})
    drain = mock.Mock(side_effect=list(drains))
    monkeypatch.setattr(worker, "drain_notification_outbox", drain)
    monkeypatch.setattr(worker.backend, "notification_users", lambda channel: [
        {"user_id": str(i), "state": {"notification_preferences": {"email": f"u{i}@example.com"}}}
        for i in range(subscribers)])
    monkeypatch.setattr(worker.backend, "sent_notification_count", lambda keys: receipts, raising=False)
    send_market_briefing.main()
    return drain


def batch(sent):
    return {"enabled": True, "claimed": sent, "sent": sent, "failed": 0}


@pytest.mark.parametrize("args", [(), ("--catchup",)])
def test_run_fails_when_a_briefing_was_not_accepted(monkeypatch, args):
    with pytest.raises(SystemExit):
        run(monkeypatch, [batch(0)], receipts=0, args=args)


def test_every_queued_batch_is_drained(monkeypatch):
    drain = run(monkeypatch, [batch(10), batch(2)], receipts=12, subscribers=12)
    assert drain.call_count == 2


def test_rerun_after_accepted_delivery_succeeds(monkeypatch):
    run(monkeypatch, [batch(0)], receipts=1)
