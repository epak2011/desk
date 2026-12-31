from datetime import datetime, timezone
import pytest
import annual_january as a

NOW = datetime(2027, 1, 1, 14, tzinfo=timezone.utc)

def fixture():
    symbols = [f'S{i:03}' for i in range(503)]
    universe = {'as_of': '2026-12-31', 'symbols': symbols, 'source': 'dated fixture'}
    prices = {t: {'adjusted_closes': {'2025-12-31': 100, '2026-12-31': 100 + i / 10}} for i, t in enumerate(symbols)}
    return universe, prices


def test_actual_exchange_holiday_and_year_end_cutoff():
    assert a.dates(2027)['planned_entry_date'] == '2027-01-04'
    assert a.dates(2027)['ranked_as_of'] == '2026-12-31'
    u, p = fixture()
    with pytest.raises(ValueError, match='not final'):
        a.rank(2027, u, p, datetime(2026, 12, 31, 21, tzinfo=timezone.utc))


def test_rank_uses_exact_dates_cap_and_full_year_eligibility():
    u, p = fixture()
    p['S502']['adjusted_closes']['2026-12-31'] = 300
    p['S501']['first_trade_date'] = '2026-03-01'
    p['S500']['adjusted_closes']['2027-01-04'] = 999999  # future price cannot affect ranking
    result = a.rank(2027, u, p, NOW)
    assert result['rankings'][0]['ticker'] == 'S500'
    assert {r['ticker'] for r in result['excluded']} == {'S501', 'S502'}
    assert len(result['rankings']) + len(result['excluded']) == 503


@pytest.mark.parametrize('value', [None, 0, -1, float('nan'), float('inf'), True])
def test_bad_or_missing_constituent_blocks_publication(value):
    u, p = fixture()
    p['S000']['adjusted_closes']['2026-12-31'] = value
    with pytest.raises(ValueError, match='Unresolved'):
        a.rank(2027, u, p, NOW)


def test_wrong_or_incomplete_membership_blocks_publication():
    u, p = fixture()
    u['as_of'] = '2026-12-30'
    with pytest.raises(ValueError):
        a.rank(2027, u, p, NOW)


def test_public_current_year_not_prior_list_and_relevance_window():
    u, p = fixture()
    ready = a.rank(2027, u, p, NOW)
    d = a.public_status(NOW, reader=lambda year: ready)
    assert d['status'] == 'ready' and d['notification_active']
    assert d['top1'] == d['top5'][:1] and d['top3'] == d['top5'][:3]
    assert 'rankings' not in d and 'symbols' not in d
    assert not a.public_status(datetime(2027, 2, 1, tzinfo=timezone.utc), lambda _: ready)['notification_active']
    ready['year'] = 2026
    assert a.public_status(NOW, lambda _: ready)['status'] == 'unavailable'


def test_preformation_and_database_failure_are_honest():
    now = datetime(2026, 12, 30, 18, tzinfo=timezone.utc)
    d = a.public_status(now, lambda _: None)
    assert d['year'] == 2027 and d['status'] == 'scheduled' and not d['notification_active']
    def broken(_):
        raise RuntimeError('private credential diagnostics')
    d = a.public_status(NOW, broken)
    assert d['status'] == 'unavailable' and 'private' not in str(d)


def test_dated_holdings_parser_rejects_stale_and_incomplete():
    import io
    import openpyxl
    from annual_january_sources import parse_holdings
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(['Holdings:', 'As of 31-Dec-2026'])
    ws.append(['Name','Ticker','Identifier','SEDOL','Weight','Sector','Shares Held','Local Currency'])
    # Realistic unique alphabetical symbols, ~100% total weight.
    for i in range(503):
        ticker = 'X' + chr(65+i//26) + chr(65+i%26)
        ws.append(['Company', ticker, 'id', 'sedol', 100/503, '-', 100, 'USD'])
    raw=io.BytesIO(); wb.save(raw)
    assert len(parse_holdings(raw.getvalue(), '2026-12-31')) == 503
    with pytest.raises(ValueError):
        parse_holdings(raw.getvalue(), '2026-12-30')


def test_ready_publication_is_immutable_and_sql_is_parameterized(monkeypatch):
    import backend_layer as backend
    from contextlib import contextmanager
    calls=[]
    class Cursor:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def execute(self,sql,params=None): calls.append((sql,params))
    class Connection:
        def cursor(self): return Cursor()
        def commit(self): pass
    @contextmanager
    def connection(): yield Connection()
    monkeypatch.setattr(backend, 'db_connection', connection)
    u,p=fixture()
    a.save(a.rank(2027,u,p,NOW))
    sql,params=calls[-1]
    assert 'ON CONFLICT DO NOTHING' in sql and 'DO UPDATE' not in sql
    assert params[:2] == (a.PROTOCOL,2027)


def test_entry_date_and_published_lists_cannot_be_from_the_future():
    u,p=fixture(); ready=a.rank(2027,u,p,NOW)
    ready['published_at']='2027-01-02T12:00:00+00:00'
    assert a.public_status(NOW,lambda _:ready)['status']=='unavailable'


def test_public_endpoint_reads_only_and_never_starts_generation(monkeypatch):
    from fastapi.testclient import TestClient
    import api_service
    marker = a.public_status(datetime(2026,12,30,18,tzinfo=timezone.utc),lambda _:None)
    monkeypatch.setattr(api_service.annual_january,'public_status',lambda: marker)
    response=TestClient(api_service.app).get('/v1/strategies/january-selection')
    assert response.status_code == 200
    assert response.json()['status']=='scheduled'
    assert response.headers['cache-control']=='no-store'


def test_scheduler_preformation_never_reads_database_or_sources(monkeypatch,capsys):
    import scripts.refresh_annual_january as runner
    class Clock:
        @staticmethod
        def now(_): return datetime(2026,12,30,18,tzinfo=timezone.utc)
        fromisoformat=staticmethod(datetime.fromisoformat)
    def forbidden(*args): raise AssertionError('No preformation collection')
    monkeypatch.setattr(runner,'datetime',Clock)
    monkeypatch.setattr(runner.annual,'load',forbidden)
    monkeypatch.setattr(runner.sources,'universe',forbidden)
    runner.main()
    assert 'scheduled' in capsys.readouterr().out


def test_scheduler_pending_is_not_a_failed_or_partial_publication(monkeypatch,capsys):
    import scripts.refresh_annual_january as runner
    class Clock:
        @staticmethod
        def now(_): return NOW
        fromisoformat=staticmethod(datetime.fromisoformat)
    monkeypatch.setattr(runner,'datetime',Clock)
    monkeypatch.setattr(runner.annual,'load',lambda _:None)
    monkeypatch.setattr(runner.annual,'load_universe',lambda _:None)
    def not_ready(_): raise ValueError('Official daily file has not reached year-end')
    monkeypatch.setattr(runner.sources,'universe',not_ready)
    monkeypatch.setattr(runner.annual,'save',lambda _:pytest.fail('Cannot publish incomplete data'))
    runner.main()
    assert 'pending' in capsys.readouterr().out
