from unittest import mock
import numpy as np
import pandas as pd
import pytest
import current_analyze
import data_trust
import decision_contract
import public_contract
import worker


def frame(n):
    close=100+np.arange(n)*.2
    return pd.DataFrame({'Open':close,'High':close*1.02,'Low':close*.98,'Close':close,'Volume':1e6},index=pd.bdate_range(end='2026-12-29',periods=n))


@pytest.mark.parametrize('n',[49,50,199,200,249,250])
def test_live_history_boundary(n):
    stock=frame(n);bench=frame(400)
    state=current_analyze.compute(stock,bench)
    assert state['history']['available_bars']==n
    if n<200:
        assert state['action']=='insufficient_history'
        assert state['ma200'] is None and state.get('setup_score') is None and state.get('trigger') is None
        assert data_trust.assess_decision_data(state)['executable'] is False
        receipt=decision_contract.build_decision_receipt('IPO',{**state,'data_trust':data_trust.assess_decision_data(state)},engine_version=current_analyze.VERSION)
        payload=public_contract.decision_payload(receipt)
        assert payload['executable'] is False
        assert payload['decision']['history']['available_bars']==n
    else:
        assert state['action']!='insufficient_history'
        assert state['history']['ma200_slope_available'] is (n>=250)


@pytest.mark.parametrize('refresh',['refresh_market_snapshot','_fresh_tactical_state'])
def test_worker_serves_blocked_short_history_context(refresh):
    stock=frame(199);bench=frame(400)
    with mock.patch.object(worker,'_download_history',return_value=stock),mock.patch.object(worker,'_download_benchmark',return_value=bench),mock.patch.object(worker,'_quote_meta',return_value={}),mock.patch.object(worker,'_capture_entry_event',return_value=({},{})),mock.patch.object(worker,'auto_log_rule_decision',return_value=False),mock.patch.object(worker.backend,'read_json_table',return_value={}),mock.patch.object(worker.backend,'upsert_json_table') as save:
        getattr(worker,refresh)('IPO')
    row=next(c.args[3] for c in save.call_args_list if c.args[0]=='rule_outputs')
    assert row['decision_receipt']['action']=='insufficient_history'
    assert row['decision_receipt']['engine_version']==current_analyze.VERSION
    assert row['decision_receipt']['data_trust']['executable'] is False
    assert row['decision_receipt']['trigger']['price'] is None


def test_legacy_interface_withholds_unsupported_action_shape():
    assert current_analyze.legacy_compute(frame(199),frame(400)) is None
    assert current_analyze.legacy_compute(frame(250),frame(400))['action'] != 'insufficient_history'
