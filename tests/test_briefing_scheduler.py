from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock
import pytest
import briefing_scheduler as scheduler
from send_market_briefing import prepared_snapshot


@pytest.mark.parametrize('stamp,expected',[
    ('2026-12-22T13:53:00Z','prepare'), ('2026-12-22T14:10:00Z','prepare'),
    ('2026-12-22T14:19:59Z','prepare'), ('2026-12-22T14:20:00Z','send'),
    ('2026-12-22T14:21:30Z','send'), ('2026-12-22T15:23:00Z','send'),
    ('2026-12-22T15:30:00Z','skip'), ('2026-12-22T12:53:00Z','prepare'),
    ('2026-07-15T12:53:00Z','prepare'), ('2026-07-15T13:20:00Z','send'),
    ('2026-07-15T14:43:00Z','skip'), ('2026-12-26T14:20:00Z','skip')])
def test_github_scheduler_handles_dst_delay_and_weekends(stamp,expected):
    assert scheduler.phase(datetime.fromisoformat(stamp.replace('Z','+00:00'))) == expected


class Clock:
    def __init__(self,stamp): self.now=datetime.fromisoformat(stamp.replace('Z','+00:00'));self.sleeps=[]
    def __call__(self): return self.now
    def sleep(self,seconds): self.sleeps.append(seconds);self.now+=timedelta(seconds=seconds)


@pytest.mark.parametrize('stamp',['2026-12-22T09:00:00Z','2026-12-23T10:14:23Z','2026-07-15T08:00:00Z','2026-12-22T13:53:00Z'])
def test_early_start_prepares_then_never_sends_before_0920(stamp):
    clock=Clock(stamp);calls=[]
    def run(args,**kwargs): calls.append((args,clock.now.astimezone(scheduler.ET)))
    scheduler.main(clock=clock,sleep=clock.sleep,run=run)
    assert len(calls)==2
    assert calls[0][0][-1]=='--refresh-only'
    assert (calls[0][1].hour,calls[0][1].minute)==(9,10)
    assert (calls[1][1].hour,calls[1][1].minute)==(9,20)
    assert all(s<=60 for s in clock.sleeps)


def test_late_start_sends_without_waiting_and_expired_start_does_nothing():
    run=MagicMock();scheduler.main(datetime(2026,12,22,15,23,tzinfo=timezone.utc),run=run)
    assert run.call_count==1 and '--refresh-only' not in run.call_args.args[0]
    run.reset_mock();scheduler.main(datetime(2026,12,22,15,30,tzinfo=timezone.utc),run=run)
    run.assert_not_called()


def test_preparation_overrun_cannot_send_after_deadline():
    clock=Clock('2026-12-22T14:13:00Z');calls=[]
    def run(args,**kwargs): calls.append(args);clock.now+=timedelta(hours=2)
    scheduler.main(clock=clock,sleep=clock.sleep,run=run)
    assert len(calls)==1 and calls[0][-1]=='--refresh-only'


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


@pytest.mark.parametrize('stamp,expected',[
    ('2026-12-23T08:59:59Z','skip'),('2026-12-23T09:00:00Z','prepare'),
    ('2026-12-23T10:14:23Z','prepare'),('2026-12-23T17:24:48Z','skip')])
def test_observed_early_and_expired_runner_cases(stamp,expected):
    assert scheduler.phase(datetime.fromisoformat(stamp.replace('Z','+00:00')))==expected
