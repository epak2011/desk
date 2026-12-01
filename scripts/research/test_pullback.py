import unittest
import numpy as np
from build_pullback import first_entry

class PullbackTimingTests(unittest.TestCase):
 def test_closing_signal_fills_next_session(self):
  self.assertEqual(first_entry(np.array([0,.1,.05,.2,0]),1,3,10),2)
 def test_last_close_cannot_create_impossible_fill(self):
  self.assertIsNone(first_entry(np.array([0,0,0,.2]),1,3,20))
 def test_already_in_drawdown_can_buy_when_cash_arrives(self):
  self.assertEqual(first_entry(np.array([.15,0,0]),1,2,10),1)
 def test_future_poisoning_cannot_change_earlier_entry(self):
  a=np.array([0,0,.1,0,0]);b=a.copy();b[-1]=.9
  self.assertEqual(first_entry(a,1,3,10),first_entry(b,1,3,10))

if __name__=='__main__':unittest.main()
