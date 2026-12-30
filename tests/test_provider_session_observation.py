from datetime import datetime, timezone
from unittest import mock
import pandas as pd
import pytest
import canonical_alerts
import decision_contract
import worker


def at(s):return datetime.fromisoformat(s)


@pytest.mark.parametrize('session,now,fresh',[
 ('2026-12-29','2026-12-29T16:00:00+00:00',True),
 ('2026-12-28','2026-12-29T16:00:00+00:00',False),
 ('2026-12-18','2026-12-21T13:00:00+00:00',True),
 ('2026-12-18','2026-12-21T16:00:00+00:00',False),
 ('2026-12-24','2026-12-25T16:00:00+00:00',True),
 ('2026-12-30','2026-12-29T16:00:00+00:00',False),
])
def test_retrieval_does_not_replace_actual_session(session,now,fresh):
 now=at(now);obs=canonical_alerts.describe_daily_observation('DEMO',pd.to_datetime([session]),now=now)
 assert obs['timestamp_kind']=='session_label'
 assert obs['session']==session
 assert canonical_alerts.price_observation_freshness('DEMO',obs,now=now)['fresh'] is fresh


def test_old_yahoo_bar_recaptured_now_stays_non_executable():
 now=at('2026-12-29T16:00:00+00:00')
 frame=pd.DataFrame({'Close':[100.,101.]},index=pd.to_datetime(['2026-12-23','2026-12-24']))
 with mock.patch.object(worker,'datetime') as clock:
  clock.now.return_value=now
  market=worker._market_payload('DEMO',frame,{'ma50':95.,'ma200':90.})
 # Producer describes its real session, never makes an old close into a current quote.
 obs=market['price_observation'];obs['retrieved_at']=now.isoformat()
 state={'action':'enter_now','price':101.,'ma50':95.,'ma200':90.,'price_observation':obs}
 with mock.patch.object(worker,'datetime') as clock,mock.patch.object(worker.backend,'read_json_table',return_value={}):
  clock.now.return_value=now
  receipt=worker._served_decision_receipt('DEMO',state)
 assert receipt['data_trust']['executable'] is False
 assert receipt['input_snapshot']['price_observation']['session']=='2026-12-24'
 assert receipt['input_snapshot']['source_as_of'] is None
 receipt['captured_at']=now.isoformat()
 rows=canonical_alerts.rows(['DEMO'],rules={'DEMO':{'decision_receipt':receipt}},markets={'DEMO':market},now=now)
 assert rows[0]['market_fresh'] is False


def test_current_stock_does_not_make_stale_benchmark_current():
 now=at('2026-12-29T16:00:00+00:00')
 current=canonical_alerts.describe_daily_observation('DEMO',pd.to_datetime(['2026-12-29']),now=now)
 old=canonical_alerts.describe_daily_observation('SPY',pd.to_datetime(['2026-12-28']),now=now)
 state={'action':'enter_now','price':100.,'ma50':95.,'ma200':90.,'price_observation':current,'benchmark_observation':old}
 with mock.patch.object(worker,'datetime') as clock,mock.patch.object(worker.backend,'read_json_table',return_value={}):
  clock.now.return_value=now
  receipt=worker._served_decision_receipt('DEMO',state)
 assert receipt['data_trust']['executable'] is False
 assert 'Benchmark comparison source is not current.' in receipt['data_trust']['blocked_reasons']
