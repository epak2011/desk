import sys
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[1]/"scripts/audited_app_replay")]
import unittest
from ledger import new_book,receipt,plan,advance
def state(price=100.,**kw):
 s={'action':'enter_now','price':price,'stop':95.,'t1':120.,'ma20':98.,'ma50':95.,'ma200':90.,'rsi14':55.,'setup_score':8.,'rs':1.1};s.update(kw);return s
def queued(s=None,mode='APP_FIXED'):
 s=s or state();return plan(new_book(),'X',s,receipt('X',s,'2021-01-04'),'2021-01-04',mode)[0]
class Checks(unittest.TestCase):
 def test_actual_numeric_starter_default_and_close_open(self):
  p=queued();self.assertEqual(p['pending']['dollars'],6250.);self.assertEqual(p['shares'],0)
  p=advance(p,(100.,100.,1.,0.),'2021-01-05',1.,1.);self.assertEqual(p['shares'],62.5);self.assertEqual(p['cash'],93750.);self.assertEqual(p['stop'],95.)
 def test_one_third_trim_once_and_break_even(self):
  p=advance(queued(),(100.,100.,1.,0.),'2021-01-05',1.,1.);s=state(125.,ma20=110.,rsi14=75.)
  p,read=plan(p,'X',s,receipt('X',s,'2021-01-05'),'2021-01-05','APP_FIXED');self.assertEqual(read['action'],'Take profit');self.assertEqual(p['pending']['kind'],'trim')
  p=advance(p,(130.,125.,1.,0.),'2021-01-06',1.,1.);self.assertAlmostEqual(p['shares'],62.5*2/3);self.assertEqual(p['stop'],100.)
  p,_=plan(p,'X',s,receipt('X',s,'2021-01-06'),'2021-01-06','APP_FIXED');self.assertIsNone(p['pending'])
 def test_real_full_exit_next_open_and_control_no_trim(self):
  p=advance(queued(),(100.,100.,1.,0.),'2021-01-05',1.,1.);s=state(125.,ma20=110.,rsi14=75.)
  c,_=plan(p,'X',s,receipt('X',s,'2021-01-05'),'2021-01-05','UNAMBIGUOUS_CONTROL');self.assertIsNone(c['pending'])
  s=state(90.);p,_=plan(p,'X',s,receipt('X',s,'2021-01-05'),'2021-01-05','APP_FIXED');self.assertEqual(p['pending']['kind'],'exit')
  p=advance(p,(85.,87.,1.,0.),'2021-01-06',1.,1.);self.assertEqual(p['shares'],0);self.assertEqual(p['fills'][-1]['price'],85.)
 def test_raise_stop_and_entry_hold_ignore_exit(self):
  p=advance(queued(),(100.,100.,1.,0.),'2021-01-05',1.,1.);p['target']=150.;s=state(106.)
  p,read=plan(p,'X',s,receipt('X',s,'2021-01-05'),'2021-01-05','APP_FIXED');self.assertEqual(read['action'],'Raise stop')
  p=advance(p,(105.,105.,1.,0.),'2021-01-06',1.,1.);self.assertEqual(p['stop'],100.)
  s=state(90.);p,_=plan(p,'X',s,receipt('X',s,'2021-01-06'),'2021-01-06','ENTRY_HOLD');self.assertIsNone(p['pending'])
 def test_split_dividend_gap_cancel_and_cap(self):
  p=advance(queued(),(50.,50.,2.,0.),'2021-01-05',1.,1.);self.assertEqual(p['shares'],125.);self.assertEqual(p['stop'],47.5)
  p=advance(p,(50.,50.,1.,1.),'2021-01-06',1.,1.);self.assertEqual(p['cash'],93875.)
  p=advance(queued(),(94.,95.,1.,0.),'2021-01-05',1.,1.);self.assertEqual(p['shares'],0);self.assertEqual(len(p['cancels']),1)
  p=queued(state(entry_size='full'));self.assertEqual(p['pending']['dollars'],20000.)
  p=advance(p,(100.,100.,1.,0.),'2021-01-05',1.,1.);p['pending']={'kind':'buy','dollars':10000.,'stop':95.,'target':120.,'decision_close':'2021-01-05','advice':'Hold','entry_action':'enter_now','entry_size':'full'}
  p=advance(p,(200.,200.,1.,0.),'2021-01-06',1.,1.);self.assertEqual(len(p['fills']),1)
 def test_exact_api_receipt_price_precedes_holding_advice(self):
  p=advance(queued(),(100.,100.,1.,0.),'2021-01-05',1.,1.);s=state(95.00000000001)
  p,read=plan(p,'X',s,receipt('X',s,'2021-01-05'),'2021-01-05','APP_FIXED')
  self.assertEqual(read['action'],'Exit');self.assertEqual(p['pending']['kind'],'exit')
if __name__=='__main__':unittest.main()


def test_fully_invested_control_has_no_hidden_25_percent_cap():
 import ledger
 s=state();p=ledger.plan_full_technical(new_book(),s,receipt('X',s,'2021-01-04'),'2021-01-04')
 assert p['shares']==0
 p=advance(p,(100.,100.,1.,0.),'2021-01-05',1.,1.)
 assert p['shares']==1000. and p['cash']==0.


def test_short_history_never_generates_a_trade_from_contradictory_enter_text():
 import ledger
 s=state(history={'status':'insufficient'},action='enter_now')
 p,_=plan(new_book(),'X',s,receipt('X',s,'2021-01-04'),'2021-01-04','APP_FIXED')
 assert p['pending'] is None
 assert ledger.plan_full_technical(new_book(),s,receipt('X',s,'2021-01-04'),'2021-01-04')['pending'] is None


def test_passive_split_dividend_control_has_no_artificial_split_profit():
 import importlib.util,pandas as pd
 path=Path(__file__).resolve().parents[1]/'scripts/audited_app_replay/run.py'
 spec=importlib.util.spec_from_file_location('audited_replay_test',path);runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
 bars=pd.DataFrame({'Open':[100.,50.,50.],'Close':[100.,50.,51.],'Stock Splits':[0.,2.,0.],'Dividends':[0.,0.,1.]},index=pd.bdate_range('2021-01-04',periods=3))
 assert runner.hold_curve(bars,25000.) == [100000.,100000.,101000.]


def test_source_state_numeric_tolerance_does_not_hide_changed_actions():
 import importlib.util
 path=Path(__file__).resolve().parents[1]/'scripts/audited_app_replay/run.py'
 spec=importlib.util.spec_from_file_location('audited_replay_equality_test',path);runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
 assert runner.equal({'price':100.},{'price':100.+1e-12})
 assert not runner.equal({'action':'watch'},{'action':'enter_now'})
