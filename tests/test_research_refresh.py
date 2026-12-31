import math
from datetime import datetime,timezone
import pytest
import january_ledger as ledger
import research_refresh as store
from scripts.refresh_strategy_research import validate_ledger


def fixture():
    dates=['2026-01-02','2026-10-05','2026-10-06','2026-12-31','2027-01-04','2027-01-05']
    stocks=['AAA','BBB','CCC','DDD','EEE']
    prices={t:{d:100+i*10+j for j,d in enumerate(dates)} for i,t in enumerate(stocks+['SPY','QQQ'])}
    prices['BBB'].pop('2026-10-06');prices['BBB'].pop('2026-12-31');prices['BBB'].pop('2027-01-04');prices['BBB'].pop('2027-01-05')
    definitions=[{'year':y,'purchase_date':entry,'year_end':f'{y}-12-31',**{f'top{n}':[{'ticker':t} for t in (stocks if y==2026 else stocks[::-1])[:n]] for n in (1,3,5)}} for y,entry in [(2026,'2026-01-02'),(2027,'2027-01-04')]]
    # BBB cannot be selected after delisting; the 2027 set uses a replacement.
    prices['FFF']={d:170+j for j,d in enumerate(dates)}
    definitions[1]['top5']=[{'ticker':t} for t in ['EEE','DDD','CCC','AAA','FFF']]
    definitions[1]['top3']=definitions[1]['top5'][:3];definitions[1]['top1']=definitions[1]['top5'][:1]
    event={'ticker':'BBB','date':'2026-10-06','cash_per_unit':120.,'source':'https://example.com/verified-action'}
    return prices,definitions,dates,[event]


def test_cash_conversion_is_not_a_forward_filled_holding_and_rebalances_once():
    p,s,d,e=fixture();result=ledger.replay(p,s,d,events=e);validate_ledger(result)
    row=next(r for r in result['results'] if r['id']=='top3')
    oct6=row['ledger'][2]
    assert oct6['cash']>0 and 'BBB' not in [h['ticker'] for h in oct6['holdings']]
    assert row['ledger'][3]['cash']==oct6['cash']
    assert row['ledger'][4]['cash']==0
    assert sum(t['side']=='cash_conversion' for t in row['journal'])==1
    assert sum(t['date']=='2027-01-04' and t['side']=='buy' for t in row['journal'])==3
    assert result['results'][3]['journal'][0]['date']=='2026-01-02'
    assert len(result['results'][3]['journal'])==1  # benchmark does not rebalance


def test_no_future_prices_or_next_year_choices_affect_2026_results():
    p,s,d,e=fixture()
    a=ledger.replay(p,s,d,end='2026-12-31',events=e)
    for values in p.values(): values['2027-01-04']=99999999
    b=ledger.replay(p,s,d,end='2026-12-31',events=e)
    assert a==b
    assert all(r['completed_years']==[2026] for r in a['results'])
    partial=ledger.replay(p,s,d,end='2026-10-06',events=e)
    assert all(r['completed_years']==[] for r in partial['results'])


def test_custom_start_is_a_fresh_account_not_a_rebased_old_path():
    p,s,d,e=fixture();r=ledger.replay(p,s,d,start_year=2027,events=e)
    assert r['start']=='2027-01-04'
    assert all(math.isclose(row['points'][0]['value'],10000,abs_tol=1e-8) for row in r['results'])
    assert all(row['journal'][0]['side']=='buy' for row in r['results'])


def test_missing_held_price_and_bad_cash_never_publish():
    p,s,d,e=fixture();del p['AAA']['2026-12-31']
    with pytest.raises(KeyError):ledger.replay(p,s,d,events=e)
    p,s,d,e=fixture();r=ledger.replay(p,s,d,events=e);r['results'][0]['ledger'][0]['cash']=1
    with pytest.raises(ValueError):validate_ledger(r)


def test_actual_closes_and_early_close_buffer():
    # Thanksgiving Friday 2026 closes at 18:00 UTC, plus two hours.
    assert store.completed_session(datetime(2026,11,27,19,59,tzinfo=timezone.utc))=='2026-11-25'
    assert store.completed_session(datetime(2026,11,27,20,1,tzinfo=timezone.utc))=='2026-11-27'
    assert store.completed_session(datetime(2026,12,31,23,1,tzinfo=timezone.utc))=='2026-12-31'
    assert store.completed_session(datetime(2027,1,1,18,tzinfo=timezone.utc))=='2026-12-31'


def test_invalid_price_matrix_is_rejected():
    d={'tickers':['SPY','QQQ','SPXL','TQQQ'],'dates':['2026-12-30','2026-12-31'],'prices':[[1,2,3,4],[2,3,4,5]],'start':'2026-12-30','end':'2026-12-31'}
    assert store.validate_prices(d)==d
    d['prices'][1][0]=float('nan')
    with pytest.raises(ValueError):store.validate_prices(d)


def test_saved_current_endpoint_uses_same_scope_and_hides_full_ledger_by_default(monkeypatch):
    p,s,d,e=fixture()
    saved={'prices':p,'selections':s,'dates':d,'events':e,'data_through':d[-1],'generated_at':'2027-01-05T23:00:00+00:00','source_sha256':'fixture'}
    monkeypatch.setattr(store,'read',lambda _:saved)
    r=ledger.current(end='2026-12-31')
    assert r['end']=='2026-12-31' and all('ledger' not in row and 'holdings' in row for row in r['results'])
    full=ledger.current(include_ledger=True);validate_ledger(full)
    with pytest.raises(ValueError):ledger.current(end='2028-01-01')


def test_published_state_cannot_roll_back_and_versions_are_preserved(monkeypatch):
    from contextlib import contextmanager
    import backend_layer as backend
    calls=[]
    class Cursor:
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def execute(self,sql,params=None):calls.append((sql,params))
    class Conn:
        def cursor(self):return Cursor()
        def commit(self):pass
    @contextmanager
    def connection():yield Conn()
    monkeypatch.setattr(backend,'db_connection',connection)
    store.publish('funds',{'prices':[]},{'data_through':'2026-12-31'})
    assert any('strategy_research_versions' in sql and 'ON CONFLICT DO NOTHING' in sql for sql,_ in calls)
    assert 'EXCLUDED.data_through >= strategy_research_latest.data_through' in calls[-1][0]
    assert isinstance(calls[-1][1][2],bytes)


def test_public_reads_do_not_start_collection_and_failure_status_is_safe(monkeypatch):
    from fastapi.testclient import TestClient
    import api_service
    monkeypatch.setattr(api_service.research_refresh,'status',lambda:{'expected_session':'2026-12-31','studies':{}})
    assert TestClient(api_service.app).get('/v1/strategies/data-status').json()['expected_session']=='2026-12-31'
    monkeypatch.setattr(api_service.january_ledger,'current',lambda *args:(_ for _ in ()).throw(KeyError('internal private diagnostic')))
    r=TestClient(api_service.app).get('/v1/strategies/january-current')
    assert r.status_code==422 and 'private' not in r.text


def test_actual_year_end_not_december_28_heuristic(monkeypatch):
    import fund_simulator as f
    from datetime import date
    data={'tickers':['SPY','QQQ','SPXL','TQQQ'],'start':'2026-01-02','end':'2026-12-30','dates':['2026-01-02','2026-12-30'],'prices':[[100]*4,[110]*4]}
    monkeypatch.setattr(f,'_prices_latest',lambda:(data,'fixture'))
    r=f.simulate(f.FundRequest(start=date(2026,1,2),end=date(2026,12,30)),completed_years_only=True)
    assert 2026 in r['partial_years'] and 2026 not in r['completed_years']
