from copy import deepcopy
from contextlib import contextmanager
from datetime import date, timedelta
from unittest.mock import MagicMock
import json
import pytest
import backend_layer as backend
import engine_evaluation as evaluation
import outcome_store as store


def historical_rows():
    rows=[]
    start=date(2026,6,1)
    for ticker in ('AAA','BBB','CCC'):
        for day in range(60):
            for seq in (0,1):
                action=('enter_now','avoid','wait','accumulate')[day%4]
                value=(day%9)-4
                row={'id':f'{ticker}-{day}-{seq}', 'ticker':ticker,
                     'ts':f'{start+timedelta(days=day)}T{10+seq}:00:00+00:00',
                     'auto_logged':True, 'rule_action':action,'rule_state':'TRENDING',
                     'rule_code_fingerprint':'abc','rule_engine_version':'frozen',
                     'price':100,'setup_score':8,'reward_risk':2,'rs':90,'vol_ratio':1.5,
                     'decision_context':{'market_regime':'Mixed','tape_class':'wide','extension_warning':day%2==0},
                     'decision_receipt':{'engine_version':'frozen','confidence':'High · recorded','private_blob':'x'*5000},
                     'decision_inputs':{'inputs':{'price':100},'bulky_snapshot':'x'*10000},
                     'private_note':'private '+('x'*10000),'user_action':'manual',
                     'shadow_evaluations':[{'candidate':'confirmed_entry_hold','version':'v1','action':'enter','eligible':True}],
                     'outcome':{'evaluation_version':evaluation.EVALUATION_VERSION,'auto_scored':True,
                         'evaluation_complete':True,'score_version':evaluation.EVALUATION_VERSION,
                         'forward_return_pct':value,'decision_return_pct':value,'benchmark_return_pct':2,
                         'excess_return_pct':value-2,'decision_excess_pct':value-2,
                         'directional_success':value>0,'credited':value>0,
                         'integrity':{'calibration_eligible':True},
                         'horizons':{'14':{'scored_date':str(start+timedelta(days=day+21)),'return_pct':value}}}}
                if day%13==0:row['outcome']=None
                if day%17==0:row.pop('decision_inputs')
                if day%19==0:row['outcome']={'evaluation_version':0}
                rows.append(row)
    rows.append(dict(rows[0],id='manual',auto_logged=False))
    rows.append(dict(rows[0],id='missing-date',ts='invalid'))
    return rows


def test_compact_full_history_cohorts_match_every_published_evidence_field():
    original=historical_rows()
    original_before=deepcopy(original)
    counts=store.population(list(reversed(original)))
    compact=[store.project(row) for row in counts['cohorts']]
    assert len(compact)<len(original)
    a=evaluation.evidence_payload(evaluation.rules_performance_snapshot(original,as_of=date(2026,10,1)),include_cases=True)
    b=evaluation.evidence_payload(store.report(compact,counts,as_of=date(2026,10,1)),include_cases=True)
    assert a==b
    assert original==original_before
    assert 'private_note' not in json.dumps(compact) and 'bulky_snapshot' not in json.dumps(compact)
    assert len(json.dumps(compact))<len(json.dumps(original))/10


@contextmanager
def fake_connection(cursor):
    conn=MagicMock()
    conn.cursor.return_value.__enter__.return_value=cursor
    yield conn


def test_run_cap_blocks_before_data_transfer_and_ledger_reservation(monkeypatch):
    cur=MagicMock();cur.fetchone.return_value=(1,32_000_001)
    monkeypatch.setattr(backend,'ensure_backend_schema',lambda:None)
    monkeypatch.setattr(backend,'db_connection',lambda:fake_connection(cur))
    reservation=MagicMock();monkeypatch.setattr(backend,'reserve_history_payload',reservation)
    with pytest.raises(backend.HistoryReadBudgetExceeded):store.OutcomeStore()._read('SELECT id,entry AS payload FROM decisions_log')
    cur.fetchall.assert_not_called();reservation.assert_not_called()


def test_shared_rolling_allowance_failure_blocks_data_transfer(monkeypatch):
    cur=MagicMock();cur.fetchone.return_value=(1,100)
    monkeypatch.setattr(backend,'ensure_backend_schema',lambda:None)
    monkeypatch.setattr(backend,'db_connection',lambda:fake_connection(cur))
    monkeypatch.setattr(backend,'reserve_history_payload',MagicMock(side_effect=backend.HistoryReadBudgetExceeded('monthly')))
    with pytest.raises(backend.HistoryReadBudgetExceeded):store.OutcomeStore()._read('SELECT id,entry AS payload FROM decisions_log')
    cur.fetchall.assert_not_called()


def test_run_budget_is_cumulative_across_reads(monkeypatch):
    cur=MagicMock();cur.fetchone.return_value=(1,20_000_000);cur.fetchall.return_value=[('a',{'id':'a'})]
    monkeypatch.setattr(backend,'ensure_backend_schema',lambda:None)
    monkeypatch.setattr(backend,'db_connection',lambda:fake_connection(cur))
    reserve=MagicMock(return_value={'reserved_bytes':22_001_024})
    monkeypatch.setattr(backend,'reserve_history_payload',reserve)
    reader=store.OutcomeStore();reader._read('SELECT id,entry AS payload FROM decisions_log')
    with pytest.raises(backend.HistoryReadBudgetExceeded):reader._read('SELECT id,entry AS payload FROM decisions_log')
    assert reserve.call_count==1 and cur.fetchall.call_count==1


def test_full_rows_are_bounded_and_incomplete_population_is_never_published(monkeypatch):
    reader=store.OutcomeStore()
    with pytest.raises(ValueError):reader.full_rows([str(i) for i in range(25)])
    reader._storage_ids={'a':'db-a'}
    monkeypatch.setattr(reader,'_read',lambda *_:[])
    with pytest.raises(RuntimeError,match='incomplete'):reader.full_rows(['a'])


def test_persist_rejects_projection_and_patches_only_evaluation_fields(monkeypatch):
    reader=store.OutcomeStore()
    with pytest.raises(ValueError,match='projection'):reader.persist(store.project({'id':'a'}))
    reader._storage_ids={'a':'db-a'}
    cur=MagicMock();cur.rowcount=1
    monkeypatch.setattr(backend,'db_connection',lambda:fake_connection(cur))
    reader.persist({'id':'a','ts':'frozen','price':99,'private_note':'keep',
                    'decision_inputs':{'original':True},'outcome':{'new':True},'shadow_backfill_version':1})
    sql,params=cur.execute.call_args.args
    assert 'entry=entry ||' in sql and params[1]=='db-a'
    assert json.loads(params[0])=={'outcome':{'new':True},'shadow_backfill_version':1}


def test_load_selects_exact_cohorts_and_does_not_silently_drop_detail(monkeypatch):
    reader=store.OutcomeStore();rows=historical_rows()
    index=[(str(i),{key:row.get(key) for key in store.INDEX_FIELDS}) for i,row in enumerate(rows)]
    calls=[]
    def read(query,params=()):
        calls.append(query)
        if len(calls)==1:return index
        ids=set(params[0]);return [(str(i),store.project(row)) for i,row in enumerate(rows) if str(i) in ids]
    monkeypatch.setattr(reader,'_read',read)
    result=reader.load()
    expected=evaluation.independent_cohorts([row for row in rows if store.eligible(row)])
    assert [row['id'] for row in result]==[row['id'] for row in expected]
    assert reader.counts=={'total_count':len(rows),'engine_count':len(rows)-1}
    monkeypatch.setattr(reader,'_read',lambda q,p=():index if not p else [])
    with pytest.raises(RuntimeError,match='incomplete'):reader.load()


def test_repair_claim_is_fixed_single_use_and_never_updates_normal_attempt(monkeypatch):
    cur=MagicMock();cur.fetchone.side_effect=[('bounded_outcome_recovery_v1',),None]
    monkeypatch.setattr(backend,'ensure_backend_schema',lambda:None)
    monkeypatch.setattr(backend,'db_connection',lambda:fake_connection(cur))
    assert backend.reserve_outcome_scoring_recovery() is True
    assert backend.reserve_outcome_scoring_recovery() is False
    for call in cur.execute.call_args_list:
        assert 'ON CONFLICT (key) DO NOTHING' in call.args[0]
        assert 'outcome_scoring_attempt' not in call.args[0] and 'UPDATE' not in call.args[0]
