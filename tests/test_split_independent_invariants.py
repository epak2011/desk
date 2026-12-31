"""Independent accounting invariants: splits cannot create passive wealth."""
import numpy as np
import pandas as pd
import pytest
import nominal_paper_accounting as nominal


@pytest.mark.parametrize('actions',[(0,2,0,.5,0,0),(0,0,3,0,0,2),(0,.1,0,10,0,0)])
def test_multiple_forward_and_reverse_splits_preserve_wealth(actions):
    dates=pd.bdate_range('2026-11-02',periods=len(actions))
    split=np.array([x or 1 for x in actions],dtype=float)
    cumulative=np.cumprod(split)
    traded=120/cumulative
    later=np.prod(split)/cumulative
    provider_close=traded/later
    demo=pd.DataFrame({k:provider_close for k in ('Open','High','Low','Close','Adj Close')},index=dates)
    demo=demo.assign(Volume=1000.,Dividends=0.,**{'Stock Splits':actions})
    restored=nominal.nominal_prices(demo)
    assert restored.Close.to_numpy()==pytest.approx(traded)
    flat=demo.copy()
    for k in ('Open','High','Low','Close','Adj Close'):flat[k]=100.
    flat['Stock Splits']=0.
    spec={'accounting_version':nominal.VERSION,'starts_on':str(dates[0].date()),'universe':['DEMO'],'cost_bps_per_side':0}
    days=nominal.catch_up(spec,{'DEMO':demo,'SPY':flat,'QQQ':flat,'SGOV':flat},{},[],recorded_at='fixture')
    assert [d['equity']['same_universe'] for d in days]==pytest.approx([1.]*len(days))
    assert days[-1]['passive']['DEMO']['shares']==pytest.approx(np.prod(split)/120)
