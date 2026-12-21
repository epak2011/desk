from datetime import datetime, timezone
from unittest.mock import MagicMock
import pytest
import briefing_scheduler as scheduler
from send_market_briefing import prepared_snapshot


@pytest.mark.parametrize('stamp,expected',[
    ('2026-12-22T14:10:00Z','prepare'), ('2026-12-22T14:19:59Z','prepare'),
    ('2026-12-22T14:20:00Z','send'), ('2026-12-22T14:21:30Z','send'),
    ('2026-12-22T14:25:00Z','send'), ('2026-12-22T14:30:00Z','skip'),
    ('2026-12-22T13:20:00Z','skip'), ('2026-07-15T13:10:00Z','prepare'),
    ('2026-07-15T13:20:00Z','send'), ('2026-07-15T14:20:00Z','skip'),
    ('2026-12-26T14:20:00Z','skip')])
def test_dedicated_scheduler_handles_dst_delay_and_weekends(stamp,expected):
    assert scheduler.phase(datetime.fromisoformat(stamp.replace('Z','+00:00'))) == expected


def test_preparation_never_sends(monkeypatch):
    run=MagicMock();monkeypatch.setattr(scheduler.subprocess,'run',run)
    scheduler.main(datetime(2026,12,22,14,10,tzinfo=timezone.utc))
    assert run.call_args.args[0][-1]=='--refresh-only'


def test_send_uses_validated_prepared_snapshot_or_refreshes(monkeypatch):
    import market_briefing
    w=MagicMock();saved={'snapshot_id':'prepared'}
    w.backend.read_json_table.return_value={'2026-12-22':saved}
    validation=MagicMock();monkeypatch.setattr(market_briefing,'validate_for_delivery',validation)
    assert prepared_snapshot(w)==saved
    w.refresh_market_regime_daily.assert_not_called()
    validation.side_effect=ValueError('stale')
    prepared_snapshot(w)
    w.refresh_market_regime_daily.assert_called_once()
