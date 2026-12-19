import json
from unittest.mock import MagicMock
import pytest
import market_briefing_research as research
import legacy_email_template
import market_briefing
from public_contract import regime_payload

URL = 'https://www.federalreserve.gov/newsevents/pressreleases/monetary20261218a.htm'
SNAPSHOT = {'day':'2026-12-18','generated_at':'2026-12-18T14:15:00+00:00','change_label':'Unchanged','watch_triggers':['Canonical condition only']}

def response(url=URL):
    story = {key:'Evidence' for key in research.FIELDS}
    story.update(url=url,headline='Source-backed event',what_happened='A verified event occurred.',published_at='',event_type='Other')
    return {'content':[{'type':'web_search_tool_result','content':[{'type':'web_search_result','url':URL,'encrypted_content':'never inspect'}]},
        {'type':'text','text':json.dumps({'dc_summary':'Synthesis', 'dc_stories':[story], 'dc_watch_triggers':['Invented allocation']})}]}


def test_research_requires_provider_source_urls_and_cannot_replace_trading_conditions():
    result = research.parse_response(response(), SNAPSHOT)
    assert result['dc_stories'][0]['url'] == URL
    assert result['dc_watch_triggers'] == SNAPSHOT['watch_triggers']
    assert result['dc_change_status'] == 'Unchanged'
    with pytest.raises(ValueError): research.parse_response(response('https://invented.example/story'), SNAPSHOT)


def test_text_url_claims_are_not_search_evidence():
    raw = response(); raw['content'] = raw['content'][1:]
    with pytest.raises(ValueError): research.parse_response(raw,SNAPSHOT)


def test_daily_cache_reuses_saved_result_without_paid_regeneration(monkeypatch):
    monkeypatch.setattr(research.backend,'has_database',lambda:True)
    connection = MagicMock(); cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = ('ready',{'version':research.VERSION,'daily_context':{'dc_summary':'Already saved'}})
    monkeypatch.setattr(research.backend,'db_connection',lambda:connection)
    generation = MagicMock(); monkeypatch.setattr(research,'generate',generation)
    assert research.load_or_generate(SNAPSHOT,'existing-app-key')['status'] == 'ready'
    generation.assert_not_called()


def test_failed_claim_does_not_create_another_paid_call(monkeypatch):
    monkeypatch.setattr(research.backend,'has_database',lambda:True)
    connection = MagicMock(); cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [None,None]
    monkeypatch.setattr(research.backend,'db_connection',lambda:connection)
    generation = MagicMock(); monkeypatch.setattr(research,'generate',generation)
    assert research.load_or_generate(SNAPSHOT,'existing-app-key')['status'] == 'generating'
    generation.assert_not_called()


def test_provider_failure_does_not_retry_or_expose_raw_diagnostics(monkeypatch):
    monkeypatch.setattr(research.backend,'has_database',lambda:True)
    connection = MagicMock(); cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [None,('2026-12-18',)]
    monkeypatch.setattr(research.backend,'db_connection',lambda:connection)
    generation = MagicMock(side_effect=RuntimeError('secret sk-credential quota details'))
    monkeypatch.setattr(research,'generate',generation)
    result=research.load_or_generate(SNAPSHOT,'existing-app-key')
    assert result['status']=='unavailable' and 'sk-credential' not in str(result)
    assert generation.call_count == 1


def test_original_template_keeps_rich_shared_fields_in_order_and_escapes_them():
    snapshot=dict(SNAPSHOT,opportunity_action='hold_off',opportunity_label='Mixed',score=0,
        macro={'ism':55.4},signals={'t1_ism':'CLEAR','t2_unemployment':'CLEAR','t3_hy_oas':'CLEAR'},
        daily_context=research.parse_response(response(),SNAPSHOT))
    story=snapshot['daily_context']['dc_stories'][0]
    story.update(what_changed='A changed expectation',tone='Relative guidance',market_reaction='Reported reaction',why_it_matters='Specific implication',watch='<script>monitor</script>')
    result=market_briefing.render(snapshot,app_url='https://desk.example',unsubscribe_url='https://desk.example/unsubscribe')
    for field in ('A changed expectation','Relative guidance','Reported reaction','Specific implication'):
        assert field in result['html'] and field in result['text']
    assert '&lt;script&gt;monitor' in result['html'] and '<script>' not in result['html']
    labels=['Morning Briefing',"Today's Market",'Market Intelligence','Market Scenarios','The Call']
    positions=[result['text'].index(label) for label in labels]
    assert positions == sorted(positions)
    assert 'Canonical condition only' in result['text'] and 'Invented allocation' not in result['text']
    news=[dict(story,title=story['headline'],research_source='daily_context')]
    assert regime_payload(dict(snapshot,news=news))['regime']['news'] == news


def test_untrusted_economic_recap_and_future_period_are_rejected():
    story={'url':'https://inflationtheguide.com/news/us-cpi-december-2026/','event_type':'Inflation','headline':'December CPI at 3.1%','what_happened':'December-to-December results'}
    assert not research.valid_story(story,SNAPSHOT)
    story['url']='https://www.bls.gov/news.release/cpi.nr0.htm'
    assert not research.valid_story(story,SNAPSHOT)
    story.update(headline='November CPI update',what_happened='Prior-period release',published_at='2026-12-20T12:00:00Z')
    assert not research.valid_story(story,SNAPSHOT)


def test_reviewed_migration_record_is_date_scoped_and_never_used_before_its_review():
    assert research.reviewed_context(SNAPSHOT) is None
    now=dict(SNAPSHOT,day='2026-12-19',generated_at='2026-12-19T23:59:00+00:00')
    record=research.reviewed_context(now)
    assert record and record['provenance']=='operator_reviewed_primary_sources' and len(record['daily_context']['dc_stories'])==2
    assert record['model'] is None
    assert research.reviewed_context(dict(now,day='2026-12-20',generated_at='2026-12-20T00:00:00+00:00')) is None
    assert research.reviewed_context(dict(now,generated_at='2026-12-19T00:00:00+00:00')) is None
