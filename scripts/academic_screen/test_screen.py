import unittest
import pandas as pd
from run import metrics,compare

class ScreenTests(unittest.TestCase):
 def test_flow_free_compounding(self):
  r=pd.Series([.01]*12,index=pd.period_range('2020-01',periods=12,freq='M'))
  m,a=metrics(r)
  self.assertAlmostEqual(m['ending_balance'],10000*1.01**12)
  self.assertEqual(m['month_end_drawdown_pct'],0)
 def test_missing_month_rejected(self):
  r=pd.Series([.01]*12,index=pd.period_range('2020-01',periods=13,freq='M').delete(3))
  with self.assertRaises(AssertionError):metrics(r)
 def test_better_same_worse(self):
  a=pd.Series([.1,.2,-.1]);b=pd.Series([.05,.20005,.1]);c=compare(a,b)
  self.assertEqual((c['better'],c['same'],c['worse']),(1,1,1))
 def test_partial_year_rejected(self):
  r=pd.Series([.01]*11,index=pd.period_range('2020-01',periods=11,freq='M'))
  with self.assertRaises(AssertionError):metrics(r)
if __name__=='__main__':unittest.main()
