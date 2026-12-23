from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import MagicMock
import json
import pandas as pd
import pytest
import market_briefing as briefing
import worker
import email_delivery

NOW = datetime(2026, 12, 16, 14, 20, tzinfo=timezone.utc)


def valid_snapshot():
    return {'day': '2026-12-16', 'generated_at': NOW.isoformat(), 'engine_version': 'test',
        'portfolio_stance': 'Mixed', 'opportunity_action': 'hold_off', 'entry_timing': 'Neutral',
        'why_today_fallback': 'RSP tracks the equal-weight S&P 500.',
        'assets': {symbol: {'last': 10000, 'change_pct': -1, 'observed_at': '2026-12-15'} for symbol in briefing.CORE_ASSETS},
        'macro': {'ism': 52, 'unemployment': 4.1, 'hy_oas_bps': 350, 'yield_curve_bps': 30,
                  'observations': {key: {'observed_at': '2026-12-01' if key in ('ism', 'unemployment') else '2026-12-15'} for key in briefing.MACRO_LIMITS}},
        'signals': {'t1_ism': 'CLEAR'}, 'snapshot_id': 'frozen-123'}


@pytest.mark.parametrize('stamp, expected', [
    ('2026-12-16T14:20:00+00:00', True), ('2026-07-15T13:20:00+00:00', True),
    ('2026-12-19T14:15:00+00:00', False), ('2026-12-16T14:19:00+00:00', False), ('2026-07-15T13:19:00+00:00', False),
    ('2026-12-16T15:30:00+00:00', False), ('2026-07-15T14:55:00+00:00', False)])
def test_schedule_obeys_eastern_dst_weekdays_and_deadline(stamp, expected):
    assert briefing.briefing_due(datetime.fromisoformat(stamp)) is expected


def test_new_download_does_not_make_stale_observations_fresh():
    snapshot = valid_snapshot()
    briefing.validate_for_delivery(snapshot, NOW)
    snapshot['assets']['SPY']['observed_at'] = '2026-12-14'
    with pytest.raises(ValueError, match='withheld'):
        briefing.validate_for_delivery(snapshot, NOW)
    snapshot = valid_snapshot()
    snapshot['macro']['observations']['unemployment']['observed_at'] = '2026-08-01'
    assert not briefing.audit_snapshot(snapshot, NOW)['executable']


def test_holiday_session_and_future_observations():
    after_holiday = datetime(2026, 12, 28, 14, 20, tzinfo=timezone.utc)
    assert briefing.latest_completed_session(after_holiday).isoformat() == '2026-12-24'
    snapshot = valid_snapshot()
    snapshot['assets']['QQQ']['observed_at'] = '2027-01-01'
    assert not briefing.audit_snapshot(snapshot, NOW)['executable']


def test_snapshot_requires_recent_completed_refresh_same_et_day():
    snapshot = valid_snapshot()
    snapshot['generated_at'] = '2026-12-16T12:00:00+00:00'
    with pytest.raises(ValueError, match='30 minutes'):
        briefing.validate_for_delivery(snapshot, NOW)


def test_renderer_uses_canonical_values_escapes_and_names_proxies():
    snapshot = valid_snapshot()
    snapshot['why_today'] = 'Wrong Russell 2000 text'
    snapshot['watch_triggers'] = ['<script>alert(1)</script>']
    result = briefing.render(snapshot, app_url='https://desk.example', unsubscribe_url='https://desk.example/?unsubscribe=token')
    assert '10,000.00' in result['html']
    assert '<script>' not in result['html']
    assert '&lt;script&gt;' in result['html']
    assert 'Russell 2000' not in result['html']
    assert 'equal-weight S&amp;P 500' in result['html']
    assert 'not an equity sentiment index' in result['html']
    assert 'https://desk.example/market' in result['html']
    assert 'hold_off' not in result['subject']
    assert result['text'] and 'Unsubscribe' in result['text']


def test_daily_key_does_not_change_when_snapshot_refreshes():
    assert briefing.delivery_key(' USER@EXAMPLE.COM ', '2026-12-16') == briefing.delivery_key('user@example.com', '2026-12-16')
    assert briefing.delivery_key('user@example.com', '2026-12-17') != briefing.delivery_key('user@example.com', '2026-12-16')


def test_decision_first_uses_engine_reason_and_keeps_all_research_with_observation_dates():
    snapshot = valid_snapshot()
    snapshot['change_detail'] = 'Stance unchanged; breadth weakened.'
    snapshot['briefing_editorial'] = {'short_tactical': 'Editorial must not override the engine reason.'}
    snapshot['daily_context'] = {'dc_stories': [dict(headline=f'Story {i}', what_happened=f'Event {i}',
        why_it_matters=f'Implication {i}', watch=f'Watch {i}', source='Official release',
        url=f'https://example.com/story/{i}', published_at='2026-12-14') for i in range(1,6)]}
    result = briefing.render(snapshot, app_url='https://desk.example', unsubscribe_url='https://desk.example/optout')
    text = result['text']
    assert text.index('The Call') < text.index('Morning Briefing') < text.index("Today's Market")
    assert text.count('The Call') == 1
    assert text.index('Stance unchanged; breadth weakened.') < text.index('Morning Briefing')
    assert 'Editorial must not override' not in text
    assert 'SPY observation: Dec 15, 2026' in text
    assert 'ISM · observation month | Dec 2026' in text
    assert 'Unemployment · observation month | Dec 2026' in text
    assert text.index('Story 3') < text.index('More market developments') < text.index('Story 4')
    for i in range(1,6):
        assert all(f'{field} {i}' in text for field in ['Story','Event','Implication','Watch'])
    assert 'Dec 14, 2026' in text
    assert 'Engine test' not in text


def test_missing_observation_dates_never_inherit_the_briefing_date():
    snapshot = valid_snapshot()
    snapshot['assets']['SPY'].pop('observed_at')
    snapshot['macro']['observations']['ism']['observed_at'] = 'not-a-date'
    result = briefing.render(snapshot, app_url='https://desk.example', unsubscribe_url='https://desk.example/optout')
    assert 'SPY observation: Date unavailable' in result['text']
    assert 'ISM · observation month | Date unavailable' in result['text']
    assert 'Detailed research is unavailable' in result['text']


def test_workflow_receipt_does_not_confuse_delivery_with_complete_research(monkeypatch,tmp_path,capsys):
    from send_market_briefing import record_verification
    summary=tmp_path/'summary.md'
    monkeypatch.setenv('GITHUB_STEP_SUMMARY',str(summary))
    snapshot=valid_snapshot()
    snapshot['briefing_editorial']={'status':'unavailable','reason':'research_format',
        'failure_code':'invalid_research_json','raw_response':'private body','secret':'secret-value'}
    result=record_verification(snapshot,'explicit_test_provider_accepted')
    assert result['content_complete'] is False
    assert result['research_failure_code']=='invalid_research_json'
    assert 'delivery success does not establish research success' in summary.read_text()
    assert 'private body' not in capsys.readouterr().out and 'secret-value' not in str(result)


def test_queue_freezes_one_snapshot_and_expires_morning_message(monkeypatch):
    for key, value in {'MARKET_BRIEFING_ENABLED':'true', 'NOTIFICATIONS_ENABLED':'true',
        'RESEND_API_KEY':'test', 'NOTIFICATION_FROM_EMAIL':'desk@example.com',
        'APP_BASE_URL':'https://desk.example', 'UNSUBSCRIBE_SECRET':'test'}.items():
        monkeypatch.setenv(key, value)
    users = MagicMock(return_value=[{'user_id':'test-user', 'state': {'notification_preferences': {'email':'user@example.com'}}}])
    enqueue = MagicMock(return_value='row-1')
    monkeypatch.setattr(worker.backend, 'notification_users', users)
    monkeypatch.setattr(worker.backend, 'enqueue_notification', enqueue)
    assert worker.queue_market_briefings(valid_snapshot(), now=NOW)['queued'] == 1
    users.assert_called_once_with(channel='market_briefing')
    assert enqueue.call_args.kwargs['expires_at'] == '2026-12-16T10:30:00-05:00'
    assert enqueue.call_args.kwargs['text_body']
    stale = valid_snapshot()
    stale['assets']['SPY']['observed_at'] = '2026-12-01'
    with pytest.raises(ValueError):
        worker.queue_market_briefings(stale, now=NOW)
    assert enqueue.call_count == 1


def test_delivery_retry_uses_same_provider_idempotency_key(monkeypatch):
    response = MagicMock()
    response.read.return_value = b'{"id":"accepted-123"}'
    urlopen = MagicMock()
    urlopen.return_value.__enter__.return_value = response
    monkeypatch.setattr(email_delivery.urllib.request, 'urlopen', urlopen)
    settings = email_delivery.DeliveryConfig(True, 'key', 'desk@example.com')
    for _ in range(2):
        email_delivery.send_email(recipient='user@example.com', subject='Market', html='<p>Market</p>',
            text='Market', config=settings, idempotency_key='notification-row-1')
    for call in urlopen.call_args_list:
        request = call.args[0]
        assert request.get_header('Idempotency-key') == 'notification-row-1'
        assert json.loads(request.data)['text'] == 'Market'


def test_market_observation_date_is_history_date():
    frame = pd.DataFrame({'Close': range(100, 160)}, index=pd.date_range('2026-09-01', periods=60))
    assert worker._series_snapshot(frame, 'SPY')['observed_at'] == '2026-10-30'


def test_missing_macro_signal_is_unknown_not_clear():
    result = worker._streamlit_regime_score(assets={}, macro={})
    assert set(result['signals'].values()) == {'UNKNOWN'}


def test_unsubscribe_api_requires_signed_identity_and_never_returns_account(monkeypatch):
    from fastapi.testclient import TestClient
    import api_service
    import unsubscribe
    monkeypatch.setenv('UNSUBSCRIBE_SECRET', 'test-secret')
    changed = MagicMock(return_value=True)
    monkeypatch.setattr(api_service.api_repository.backend_layer, 'unsubscribe_notifications', changed)
    client = TestClient(api_service.app)
    assert client.post('/v1/notifications/unsubscribe', json={'token':'invalid'}).status_code == 422
    changed.assert_not_called()
    token = unsubscribe.create_token('user-123', 'user@example.com', 'test-secret')
    response = client.post('/v1/notifications/unsubscribe', json={'token':token})
    assert response.json() == {'status':'unsubscribed'}
    changed.assert_called_once_with('user-123', 'user@example.com')


def test_intraday_refresh_cannot_certify_yesterdays_prices_as_current():
    snapshot = valid_snapshot()
    afternoon = datetime(2026, 12, 16, 19, 0, tzinfo=timezone.utc)
    result = briefing.audit_snapshot(snapshot, afternoon)
    assert not result['executable']
    assert result['expected_equity_session'] == '2026-12-16'


def test_fred_retries_transient_timeout_preserving_observation_date(monkeypatch):
    from io import StringIO
    response = MagicMock()
    response.__enter__.return_value = StringIO("observation_date,T10Y2Y\n2026-12-15,0.18\n")
    fetch = MagicMock(side_effect=[TimeoutError(), TimeoutError(), response])
    monkeypatch.setattr(worker.urllib.request, 'urlopen', fetch)
    rows = worker._fred_observations('T10Y2Y')
    assert fetch.call_count == 3
    assert fetch.call_args.kwargs['timeout'] == 20
    assert rows == [{'observed_at': '2026-12-15', 'value': 0.18, 'source': 'FRED', 'series_id': 'T10Y2Y'}]


def test_fred_exhaustion_remains_missing(monkeypatch):
    monkeypatch.setattr(worker.market_briefing_sources, 'fred_recent_observations', MagicMock(return_value=[]))
    fetch = MagicMock(side_effect=TimeoutError())
    monkeypatch.setattr(worker.urllib.request, 'urlopen', fetch)
    assert worker._fred_observations('T10Y2Y') == []
    assert fetch.call_count == 3


def test_validation_identifies_failed_source():
    snapshot = valid_snapshot()
    snapshot['macro']['yield_curve_bps'] = None
    with pytest.raises(ValueError, match='yield_curve_bps: missing or stale'):
        briefing.validate_for_delivery(snapshot, NOW)


def test_email_summary_matches_app_labels_and_context_explains_conditions():
    snapshot = valid_snapshot()
    snapshot.update(opportunity_label='Mixed', change_label='Unchanged', change_detail='Stance unchanged.')
    context = worker._regime_decision_context(stance='Mixed', score=1,
        assets={'SPY': {'vs_20d_pct': 1.6, 'vs_50d_pct': -1.2, 'return_20d_pct': 2},
                'RSP': {'return_20d_pct': -0.8}, '^VIX': {'last': 17.5}}, errors={},
        canonical={'window': 'Mixed', 'action': 'Hold Off', 'timing': 'Acceptable'})
    snapshot['why_today_fallback'] = context['why_today']
    result = briefing.render(snapshot, app_url='https://desk.example', unsubscribe_url='https://desk.example/optout')
    summary = result['text'].split('Morning Briefing')[1].split("Today's Market")[0]
    assert 'Be selective' in summary and 'Longer-term outlook' in summary
    assert 'Expansion' not in summary and 'Portfolio Stance' not in summary
    today_context = result['text'].split("Today's Context")[1].split('Forward Watch')[0]
    assert 'short-term recovery' in today_context and 'not broadly shared' in today_context
    assert 'Stance unchanged.' not in today_context
    assert 'VIX is 17.5' not in today_context


def test_missing_trend_is_not_presented_as_a_confirmed_breakdown():
    result = worker._regime_decision_context(stance='Mixed', score=0, assets={}, errors={})
    assert 'required moving-average reading is unavailable' in result['why_today']
    assert 'SPY is below both' not in result['why_today']


def test_history_audit_reads_counts_without_history_transfer_or_generation(monkeypatch,capsys):
    import send_market_briefing
    connection=MagicMock()
    cursor=connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value=(100,40_000_000,90,5_000_000)
    monkeypatch.setattr(worker.backend,'db_connection',lambda:connection)
    history=MagicMock(side_effect=AssertionError('full history transfer'))
    refresh=MagicMock(side_effect=AssertionError('new generation'))
    monkeypatch.setattr(worker.backend,'read_decision_logs',history)
    monkeypatch.setattr(worker,'refresh_market_regime_daily',refresh)
    monkeypatch.setattr('sys.argv',['send_market_briefing.py','--audit-history'])
    send_market_briefing.main()
    result=json.loads(capsys.readouterr().out)
    assert result['engine_bytes']==5_000_000 and result['history_metadata_only'] is True
    history.assert_not_called();refresh.assert_not_called()


@pytest.mark.parametrize('stamp,expected',[
    ('2026-12-23T19:00:00Z',True),('2026-12-23T21:30:00Z',False),
    ('2026-12-26T19:00:00Z',False),('2026-12-23T14:19:59Z',False)])
def test_catchup_requires_explicit_daytime_window(stamp,expected):
    now=datetime.fromisoformat(stamp.replace('Z','+00:00'))
    assert briefing.catchup_due(now) is expected
    if now.hour>=19:assert briefing.briefing_due(now) is False


def test_delayed_recovery_keeps_day_key_freshness_and_expiration(monkeypatch):
    for key,value in {'MARKET_BRIEFING_ENABLED':'true','NOTIFICATIONS_ENABLED':'true','RESEND_API_KEY':'test',
        'NOTIFICATION_FROM_EMAIL':'desk@example.com','APP_BASE_URL':'https://desk.example','UNSUBSCRIBE_SECRET':'test'}.items():
        monkeypatch.setenv(key,value)
    now=datetime(2026,12,23,19,0,tzinfo=timezone.utc)
    snapshot=valid_snapshot();snapshot.update(day='2026-12-23',generated_at=now.isoformat())
    for item in snapshot['assets'].values():item['observed_at']='2026-12-23'
    users=MagicMock(return_value=[{'user_id':'test-user','state':{'notification_preferences':{'email':'user@example.com'}}}])
    enqueue=MagicMock(return_value='row-1')
    monkeypatch.setattr(worker.backend,'notification_users',users)
    monkeypatch.setattr(worker.backend,'enqueue_notification',enqueue)
    assert worker.queue_market_briefings(snapshot,now=now)['waiting'] is True
    assert worker.queue_market_briefings(snapshot,now=now,catchup=True)['queued']==1
    queued=enqueue.call_args.kwargs
    assert queued['digest_key']==briefing.delivery_key('user@example.com','2026-12-23')
    assert queued['expires_at']=='2026-12-23T14:15:00-05:00'
    assert queued['subject'].startswith('[Delayed delivery]')
    assert '02:00 PM EST' in queued['text_body'] and 'Morning Briefing' not in queued['text_body']
    assert 'delivery_notice' not in snapshot
    snapshot['assets']['SPY']['observed_at']='2026-12-22'
    with pytest.raises(ValueError,match='withheld'):worker.queue_market_briefings(snapshot,now=now,catchup=True)
    assert enqueue.call_count==1


def test_explicit_recovery_refresh_does_not_pass_model_credentials(monkeypatch):
    dates=pd.bdate_range(end='2026-12-23',periods=220)
    frame=pd.DataFrame({'Close':range(100,320)},index=dates)
    monkeypatch.setattr(worker,'_download_history',lambda _:frame)
    monkeypatch.setattr(worker,'_macro_regime_inputs',lambda:{})
    monkeypatch.setattr(worker,'_fetch_regime_news',lambda:([],{}))
    monkeypatch.setattr(worker.market_briefing_sources,'collect',lambda:{'news':[],'calendar':[],'calendar_coverage':{},'checked_at':'2026-12-23T19:00:00Z'})
    monkeypatch.setattr(worker.backend,'read_json_table',lambda *_a,**_k:{})
    monkeypatch.setattr(worker.backend,'upsert_json_table',MagicMock())
    monkeypatch.setattr(worker,'_crypto_regime_snapshot',lambda *_a,**_k:{})
    monkeypatch.setattr(worker,'_streamlit_regime_score',lambda **_:dict(score=0,window='Mixed',action='Hold Off',timing='Acceptable',signals={},drivers=[],risks=[]))
    monkeypatch.setattr(worker,'_api_key',lambda:'existing-credential-must-not-be-used')
    monkeypatch.setattr(worker.market_briefing,'audit_snapshot',lambda *_a,**_k:{'status':'trusted','executable':True})
    research=MagicMock(return_value={'status':'unavailable'})
    monkeypatch.setattr(worker.market_briefing_research,'load_or_generate',research)
    worker.refresh_market_regime_daily({'skip_research_generation':True})
    assert research.call_args.args[1]==''
