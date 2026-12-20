from datetime import datetime, timezone
import pytest
import market_briefing_sources as sources
import market_briefing as briefing
from public_contract import regime_payload

NOW = datetime(2026, 12, 18, 14, 15, tzinfo=timezone.utc)
BEA = '''<table id="release-schedule-table"><tr><th>Year 2026</th><th></th><th>Release</th></tr>
<tr><td><div>December 23</div><small>8:30 AM</small></td><td>News</td><td>Personal Income and Outlays, November 2026</td></tr>
<tr><td>December 17 8:30 AM</td><td>News</td><td>GDP prior release</td></tr>
<tr><td>To Be Rescheduled</td><td>News</td><td>Unknown release</td></tr></table>'''
RSS = '''<rss><channel><item><title>Federal Reserve holds rates</title><description>&lt;b&gt;Rates&lt;/b&gt; remain unchanged.</description><link>https://example.com/fed</link><pubDate>Fri, 18 Dec 2026 12:00:00 GMT</pubDate></item>
<item><title>Future story</title><link>https://example.com/future</link><pubDate>Sat, 19 Dec 2026 12:00:00 GMT</pubDate></item>
<item><title>Old story</title><link>https://example.com/old</link><pubDate>Fri, 11 Dec 2026 12:00:00 GMT</pubDate></item></channel></rss>'''


def test_bea_uses_source_year_and_time_never_guesses_missing_dates():
    rows = sources.parse_bea(BEA)
    assert len(rows) == 2
    assert rows[0]['starts_at'] == '2026-12-23T08:30:00-05:00'
    assert rows[0]['event'].endswith('November 2026')
    with pytest.raises(ValueError): sources.parse_bea('<table>Access denied</table>')


def test_bls_timezone_and_utc_and_blocked_html():
    ics = 'BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART;TZID=US-Eastern:20260715T083000\nSUMMARY:Consumer Price Index\nEND:VEVENT\nBEGIN:VEVENT\nDTSTART:20261223T133000Z\nSUMMARY:Employment\nEND:VEVENT\nEND:VCALENDAR'
    rows = sources.parse_bls(ics)
    assert rows[0]['starts_at'].endswith('-04:00')
    assert rows[1]['starts_at'].endswith('+00:00')
    with pytest.raises(ValueError): sources.parse_bls('<html>Access denied</html>')


def test_feed_requires_fresh_date_and_preserves_attribution():
    rows = sources.parse_feed(RSS, 'Example Wire', NOW)
    assert len(rows) == 1
    assert rows[0]['summary'] == 'Rates remain unchanged.'
    assert rows[0]['summary_source'] == 'Example Wire'
    assert rows[0]['published_at'] == '2026-12-18T12:00:00+00:00'


def test_collection_keeps_partial_official_coverage_and_filters_past_events(monkeypatch):
    def download(url):
        if url == sources.CALENDARS['BEA']: return BEA
        if url == sources.CALENDARS['BLS']: return '<html>Access denied</html>'
        return RSS
    monkeypatch.setattr(sources, 'download', download)
    result = sources.collect(NOW)
    assert result['calendar_coverage'] == {'BEA': 'verified', 'BLS': 'unavailable'}
    assert len(result['calendar']) == 1
    assert result['calendar'][0]['source'] == 'BEA'
    assert result['calendar'][0]['why_it_matters']
    assert len(result['news']) == 4
    assert not any(row['source'] == 'Federal Reserve' for row in result['news'])


def test_detailed_email_contains_canonical_crypto_calendar_and_news_without_html_injection():
    snapshot = {'day':'2026-12-18', 'generated_at':NOW.isoformat(), 'score':0,
        'opportunity_action':'hold_off', 'change_detail':'Score unchanged from prior snapshot.',
        'assets':{}, 'macro':{}, 'economic_calendar':sources.parse_bea(BEA)[:1],
        'calendar_coverage':{'BEA':'verified','BLS':'unavailable'},
        'news':[{**sources.parse_feed(RSS,'Example Wire',NOW)[0], 'summary':'<script>bad</script>'}],
        'crypto_regime':{'cycle':{'label':'Bear','detail':'Cycle context'}, 'metrics':{'btc_price':44000,'eth_price':1400,'btc_dominance_is_estimate':True},
            'narrative':[{'heading':'Positioning','body':'Dominance is 55%.'},{'heading':'Conviction','body':'Canonical conviction.'}]}}
    result = briefing.render(snapshot, app_url='https://desk.example',unsubscribe_url='https://desk.example/optout')
    for label in ('Morning Briefing', "Today's Market", "Today's Context", 'Forward Watch · next 1–7 days', "Market Intelligence · Today's Key Developments", 'Market Scenarios & Signals', 'The Call', 'Crypto'):
        assert label in result['text']
    assert 'BTC $44,000' in result['html']
    assert 'Canonical conviction.' in result['html'] and 'Dominance is 55%' not in result['html']
    assert 'Calendar is partial' in result['text']
    assert '08:30 AM EST' in result['text'] and 'Dec 23' in result['text']
    assert '<script>' not in result['html'] and '&lt;script&gt;' in result['html']
    assert 'Score 0' in result['text']
    assert '#031A6B' in result['html'] and '#266EFF' in result['html'] and 'trading-desk-email-logo.png' in result['html'] and '#5B3F8A' not in result['html'] and 'max-width:600px' in result['html']
    assert len(result['html'].encode()) < 90_000
    payload = regime_payload(snapshot)['regime']
    assert payload['economic_calendar'] == snapshot['economic_calendar']
    assert payload['news'][0]['summary'] == '<script>bad</script>'  # Presentation escapes; API remains data.


def test_retained_macro_preserves_original_period_and_does_not_make_stale_data_fresh():
    saved={'day':{'generated_at':'2026-12-17T14:00:00Z','macro':{
        'yield_curve_bps':18,'unemployment':4.0,'unemployment_previous':4.1,
        'hy_oas_bps':350,'observations':{
            'yield_curve_bps':{'observed_at':'2026-12-16','source':'FRED','series_id':'T10Y2Y'},
            'unemployment':{'observed_at':'2026-11-01','source':'FRED'},
            'hy_oas_bps':{'observed_at':'2026-11-15','source':'FRED'}}}}}
    result=sources.retain_verified_macro({'yield_curve_bps':None,'unemployment':None,'hy_oas_bps':None},saved,briefing.MACRO_LIMITS,NOW)
    assert result['yield_curve_bps']==18 and result['unemployment_previous']==4.1
    assert result['observations']['yield_curve_bps']['observed_at']=='2026-12-16'
    assert result['observations']['unemployment']['observed_at']=='2026-11-01'
    assert result['hy_oas_bps'] is None
    current={'yield_curve_bps':20,'observations':{'yield_curve_bps':{'observed_at':'2026-12-17'}}}
    assert sources.retain_verified_macro(current,saved,briefing.MACRO_LIMITS,NOW)['yield_curve_bps']==20


def test_email_crypto_uses_app_tones_navy_text_and_inline_fonts_instead_of_legacy_styles():
    from html.parser import HTMLParser
    from email_brand import crypto_surface
    snapshot={'day':'2026-12-18','generated_at':NOW.isoformat(),'assets':{},'macro':{},
        'crypto_regime':{'metrics':{'btc_price':47186,'eth_price':1569},
            'trend':{'label':'Bear','tone':'negative'},
            'opportunity':{'label':'Yes, small','tone':'caution'},
            'positioning':{'label':'Lean alts','tone':'caution'},
            'narrative':[{'heading':'Conviction','body':'Exact canonical conviction.'}]}}
    result=briefing.render(snapshot,app_url='https://desk.example',unsubscribe_url='https://desk.example/optout')
    crypto=result['html'].split('>Crypto</div>',1)[1].split('>Source dates and freshness</div>',1)[0]
    assert 'font-style:italic' not in crypto
    assert all(label in result['text'] for label in ('Bull or bear?','Good time to add?','BTC or alts?','Exact canonical conviction.'))
    assert all(value in crypto for tone in ('negative','caution') for value in crypto_surface(tone))
    assert 'color:#031A6B' in crypto
    for legacy in ('#8B2A2A','#9B6214','#FDF6E3','#FAF0EE'):
        assert legacy not in result['html']
    class Fonts(HTMLParser):
        def handle_starttag(self,tag,attrs):
            if tag in ('td','div','strong','a'):
                assert "font-family:&#x27;Inter Tight&#x27;" not in dict(attrs).get('style','')
                assert "font-family:'Inter Tight','Segoe UI',system-ui,sans-serif;" in dict(attrs).get('style','')
    Fonts().feed(result['html'])


def test_fred_recent_observations_parse_only_the_dated_official_table():
    html='<div>Updated: 2026-12-18; other data 999</div><table id="recent-obs"><tr><td>2026-12-17:&nbsp;</td><td class="series-obs value">3.71</td></tr><tr><td>2026-12-16:&nbsp;</td><td>3.89</td></tr></table>'
    rows=sources.parse_fred_recent(html,'BAMLH0A0HYM2')
    assert [row['value'] for row in rows]==[3.89,3.71]
    assert rows[-1]['observed_at']=='2026-12-17' and rows[-1]['series_id']=='BAMLH0A0HYM2'
    assert sources.parse_fred_recent('<html>Access denied</html>','BAMLH0A0HYM2')==[]
