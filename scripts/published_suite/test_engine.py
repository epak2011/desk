import unittest
import numpy as np
import pandas as pd
from run_suite import allocation,equal_risk,replay,REQUIRED

class ReplayTests(unittest.TestCase):
 def test_overnight_return_belongs_to_old_position_before_rebalance(self):
  dates=pd.to_datetime(['2020-01-30','2020-01-31','2020-02-03','2020-02-04'])
  close=pd.DataFrame({'SPY':[100.,100.,100.,100.],'QQQ':[100.,100.,100.,100.]},index=dates)
  op=close.copy();op.loc['2020-02-03','SPY']=200.
  cache={('SPY','2020-01-30'):{'SPY':1.},('SPY','2020-01-31'):{'QQQ':1.}}
  r=replay('SPY',op,close,'2020-01-31','2020-02-04',cache)
  self.assertEqual(list(r['values']),[10000.,20000.,20000.]);self.assertEqual(r['ledger'][1]['signal'],'2020-01-31');self.assertEqual(r['ledger'][1]['execution'],'2020-02-03')
 def test_future_prices_cannot_change_any_signal(self):
  from pathlib import Path
  data={p.stem:pd.read_csv(p,index_col='Date',parse_dates=True)['Adj Close'] for p in Path('outputs/published-strategy-suite/provider').glob('*.csv')}
  h=pd.DataFrame(data);cut=pd.Timestamp('2019-12-31');poison=h.copy();poison.loc[poison.index>cut]*=1000
  for rule in ['faber','dual','sector','volatility','risk_parity']:
   self.assertEqual(allocation(rule,h.loc[:cut]),allocation(rule,poison.loc[:cut]))
 def test_equal_risk_solver_balances_correlated_risks(self):
  cov=np.array([[.04,.01,.002],[.01,.01,-.001],[.002,-.001,.0025]])
  w=equal_risk(cov);rc=w*(cov@w);rc/=sum(rc)
  np.testing.assert_allclose(rc,np.ones(3)/3,atol=1e-7);self.assertAlmostEqual(w.sum(),1);self.assertTrue((w>0).all())
 def test_volatility_scaling_uses_previous_month_only_and_caps_exposure(self):
  index=pd.bdate_range('2019-11-01','2019-12-31');h=pd.DataFrame({'SPY':100*np.exp(np.arange(len(index))*.001)},index=index)
  self.assertEqual(allocation('volatility',h),{'SPY':1.0})
  h.loc[h.index.month==12,'SPY']*=np.tile([.8,1.2],len(h.loc[h.index.month==12])//2+1)[:len(h.loc[h.index.month==12])]
  self.assertLess(allocation('volatility',h)['SPY'],.01)
if __name__=='__main__':unittest.main()
