import importlib.util
from pathlib import Path
import pandas as pd
import pytest

SPEC=importlib.util.spec_from_file_location('scorecard',Path(__file__).resolve().parents[1]/'scripts/strategy_scorecard.py')
scorecard=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(scorecard)

def test_dates_cannot_silently_align():
    with pytest.raises(ValueError,match='dates differ'):
        scorecard.counts(pd.Series([1],index=[2020]),pd.Series([1],index=[2021]))

def test_ties_and_negative_returns_have_complete_denominator():
    result=scorecard.counts(pd.Series([10.,-10.,0.],index=[1,2,3]),pd.Series([9.,-9.,0.],index=[1,2,3]))
    assert result==dict(better=1,same=1,worse=1,observations=3)

def test_sources_panels_and_no_false_fresh_accounts(tmp_path):
    report=scorecard.build(tmp_path)
    assert report['eligible_to_implement'] is False
    for p in report['panels']:
        for r in p['results']:
            assert r['fresh_account_ending_balance'] is None
            assert r['years']==p['end_year']-p['start_year']+1
            for b in ['spy','qqq']:
                assert sum(r[b][k] for k in ['better','same','worse'])==r['years']
            if p['start_year']<2011:
                assert r['daily_drawdown_pct'] is None
    assert 'TQQQ' in report['panels'][1]['unavailable']
    assert 'faber' in report['panels'][1]['unavailable']
    assert report['panels'][2]['start_year']==2001
    assert any(r['id']=='top1' for r in report['panels'][2]['results'])
