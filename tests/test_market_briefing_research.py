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


def test_json_can_follow_preamble_braces_or_span_citation_text_blocks():
    raw=response()
    text=raw['content'][-1]['text']
    raw['content'].insert(1,{'type':'text','text':'Context {not a JSON object}. '})
    assert research.parse_response(raw,SNAPSHOT)['dc_stories'][0]['url']==URL
    # A citation can split text within a JSON string. Newlines must not corrupt it.
    cut=text.index('verified')+3
    raw=response(); raw['content'][-1:] = [{'type':'text','text':text[:cut]}, {'type':'text','text':text[cut:]}]
    assert research.parse_response(raw,SNAPSHOT)['dc_stories'][0]['what_happened']=='A verified event occurred.'


@pytest.mark.parametrize('stop',['pause_turn','max_tokens','refusal','tool_use'])
def test_incomplete_provider_turn_is_not_a_source_validation_failure(stop):
    raw=dict(response(),stop_reason=stop)
    with pytest.raises(research.ResearchFailure) as error: research.parse_response(raw,SNAPSHOT)
    assert error.value.code == 'incomplete_'+stop


def test_tool_error_and_uncited_story_have_distinct_safe_diagnostics():
    raw={'content':[{'type':'web_search_tool_result','content':{
        'type':'web_search_tool_result_error','error_code':'max_uses_exceeded','text':'secret'}}]}
    with pytest.raises(research.ResearchFailure) as error: research.parse_response(raw,SNAPSHOT)
    assert error.value.code=='search_tool_error'
    assert error.value.diagnostics=={'search_errors':['max_uses_exceeded']}
    with pytest.raises(research.ResearchFailure) as error: research.parse_response(response('https://invented.example/story'),SNAPSHOT)
    assert error.value.code=='no_verified_stories'
    assert error.value.diagnostics['rejected']['uncited_url']==1


def test_private_replay_evidence_excludes_opaque_data_and_request_metadata():
    raw=dict(response(),api_key='secret',stop_reason='end_turn',usage={'input_tokens':123})
    result=research.evidence_record(raw)
    assert 'encrypted_content' not in json.dumps(result) and 'secret' not in json.dumps(result)
    assert research.parse_response(result,SNAPSHOT)['dc_stories'][0]['url']==URL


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


def test_parser_upgrade_replays_saved_evidence_without_another_paid_claim(monkeypatch):
    monkeypatch.setattr(research.backend,'has_database',lambda:True)
    connection=MagicMock(); cursor=connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value=('unavailable',{'version':research.VERSION,'reason':'source_validation'})
    monkeypatch.setattr(research.backend,'db_connection',lambda:connection)
    monkeypatch.setattr(research,'replay_saved_response',lambda snapshot,cursor:research.parse_response(response(),snapshot))
    generation=MagicMock(); monkeypatch.setattr(research,'generate',generation)
    result=research.load_or_generate(SNAPSHOT,'existing-app-key')
    assert result['status']=='ready' and result['provenance']=='provider_search_replay'
    assert result['parser_version']==research.PARSER_VERSION
    generation.assert_not_called()


def test_missing_legacy_evidence_is_not_replaced_with_a_paid_retry(monkeypatch):
    monkeypatch.setattr(research.backend,'has_database',lambda:True)
    connection=MagicMock(); cursor=connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value=('unavailable',{'version':research.VERSION,'reason':'source_validation'})
    monkeypatch.setattr(research.backend,'db_connection',lambda:connection)
    monkeypatch.setattr(research,'replay_saved_response',lambda snapshot,cursor:None)
    generation=MagicMock(); monkeypatch.setattr(research,'generate',generation)
    result=research.load_or_generate(SNAPSHOT,'existing-app-key')
    assert result['status']=='unavailable' and result['failure_code']=='legacy_response_not_retained'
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
    labels=['The Call','Morning Briefing',"Today's Market",'Market Intelligence','Market Scenarios']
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


def test_free_saved_response_diagnostic_reports_empty_provider_stories(monkeypatch):
    from contextlib import contextmanager
    cur = MagicMock()
    cur.fetchone.side_effect = [('market_briefing_research_evidence',), ({'stop_reason':'end_turn','content':[
        {'type':'web_search_tool_result','content':[{'type':'web_search_result','url':'https://www.reuters.com/test'}]},
        {'type':'text','text':'{"dc_summary":"","dc_stories":[]}'}]},)]
    @contextmanager
    def connection():
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        yield conn
    monkeypatch.setattr(research.backend,'db_connection',connection)
    result = research.diagnose_saved_response({'day':'2026-12-21','generated_at':'2026-12-21T15:00:00Z'})
    assert result['returned_story_count'] == 0
    assert result['failure_code'] == 'no_verified_stories'
    assert result['search_url_count'] == 1
    assert all(call.args[0].startswith('SELECT') for call in cur.execute.call_args_list)
    assert 'reuters.com' not in str(result)


def test_discovery_hints_require_dated_trusted_publisher_evidence():
    base={'evidence_type':'publisher_rss','source':'Federal Reserve','title':'An official release',
          'url':URL,'published_at':'2026-12-18T12:00:00Z','summary':'Publisher excerpt'}
    snapshot=dict(SNAPSHOT,news=[dict(base,url='https://untrusted.example/story'),
        dict(base,published_at='2026-12-19T12:00:00Z'),dict(base,published_at='2026-11-01T00:00:00Z'),
        dict(base,evidence_type='model_claim'),base,base])
    hints=research.research_candidates(snapshot)
    assert len(hints)==1 and hints[0]['url']==URL
    # Hints never bypass the provider-citation requirement.
    raw=response();raw['content']=raw['content'][1:]
    with pytest.raises(research.ResearchFailure):research.parse_response(raw,snapshot)


def test_generation_uses_server_domain_filter_and_grounded_hints_without_retry(monkeypatch):
    import anthropic
    create=MagicMock(return_value=response())
    client=MagicMock();client.messages.create=create
    constructor=MagicMock(return_value=client)
    monkeypatch.setattr(anthropic,'Anthropic',constructor)
    monkeypatch.setattr(research,'save_response',lambda *_:None)
    research.generate(SNAPSHOT,'test-key')
    assert create.call_count==1
    assert create.call_args.kwargs['tools'][0]['allowed_domains']==list(research.TRUSTED_DOMAINS)
    assert create.call_args.kwargs['tools'][0]['max_uses']==3
    assert constructor.call_args.kwargs['max_retries']==0


def test_overnight_refresh_does_not_consume_morning_research_claim(monkeypatch):
    monkeypatch.setattr(research.backend,'has_database',lambda:True)
    connection=MagicMock();cursor=connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value=None
    monkeypatch.setattr(research.backend,'db_connection',lambda:connection)
    generation=MagicMock();monkeypatch.setattr(research,'generate',generation)
    result=research.load_or_generate(dict(SNAPSHOT,generated_at='2026-12-18T08:59:59Z'),'existing-key')
    assert result['reason']=='morning_research_pending'
    assert not any('INSERT INTO' in call.args[0] for call in cursor.execute.call_args_list)
    generation.assert_not_called()
