import copy,unittest
from fastapi.testclient import TestClient
from api_service import app
import pullback_research as p
import valuation_research as v
from strategy_research import ResearchUnavailable

class IndexResearchTests(unittest.TestCase):
 def test_public_saved_evidence_and_denominators(self):
  client=TestClient(app)
  for url,module in [('/v1/strategies/pullbacks',p),('/v1/strategies/valuation-rates',v)]:
   response=client.get(url);self.assertEqual(response.status_code,200);d=response.json()
   self.assertEqual(d,module.snapshot());self.assertIs(d['research_only'],True);self.assertIs(d['eligible_to_implement'],False)
  d=p.snapshot()
  for g in d['results']:
   for r in g['summary']:
    self.assertEqual(r['better']+r['same']+r['worse'],r['cohorts'])
    self.assertAlmostEqual(r['beat_pct'],100*r['better']/r['cohorts'])
    if g['lookback']=='252':
     rows=p.cohorts(g['ticker'],g['years'],r['threshold'],g['era'])['cohorts']
     self.assertEqual(len(rows),r['cohorts']);self.assertEqual(sum(not x['invested'] for x in rows),r['never_entered'])
     for x in rows:
      self.assertAlmostEqual((x['strategy_value']-x['immediate_value'])/100,x['gap_pp'])
      if x['entry']:
       self.assertLess(x['signal'],x['entry']);self.assertLessEqual(x['start'],x['entry']);self.assertLessEqual(x['entry'],x['end'])
       self.assertGreaterEqual(x['signal_drawdown_pct']+1e-8,r['threshold'])
      else:self.assertEqual(x['strategy_value'],10000)
 def test_selected_scope_and_invalid_requests(self):
  c=TestClient(app);url='/v1/strategies/pullbacks/cohorts'
  d=c.get(url,params={'ticker':'SPY','years':5,'threshold':50,'era':'since_2011'}).json()
  self.assertEqual(d,p.cohorts('SPY',5,50,'since_2011'))
  for params in [{'ticker':'TQQQ'},{'years':2},{'threshold':12},{'era':'best'}]:self.assertEqual(c.get(url,params=params).status_code,422)
 def test_valuation_independent_annual_accounting_and_timing(self):
  d=v.snapshot()
  self.assertFalse(d['source_audit']['matches_slide'])
  self.assertAlmostEqual(d['source_audit']['current_r_squared_pct'],41.4530840366,places=6)
  for r in d['ledger']:
   self.assertEqual(r['training_last'],r['year']-1);self.assertEqual(r['return_year'],r['year']+1);self.assertGreaterEqual(r['training_count'],20)
   self.assertEqual(r['signals']['rates_expanding'],r['residual_pp']>0)
  for s in d['summaries']:
   value=10000;counts=[0,0,0]
   for r in d['ledger']:
    if not s['start']<=r['return_year']<=s['end']:continue
    outcome=r['equity_return'] if r['signals'][s['rule']] else 0
    value*=1+outcome;gap=(outcome-r['equity_return'])*100
    counts[0 if gap>.01 else 2 if gap<-.01 else 1]+=1
   self.assertAlmostEqual(value,s['ending_value'],places=6);self.assertEqual(counts,[s['better'],s['same'],s['worse']])
 def test_digest_failure_closed(self):
  from unittest.mock import patch
  for module in [p,v]:
   module._saved.cache_clear()
   with patch('pathlib.Path.read_bytes',return_value=b'corrupt'):
    with self.assertRaises(ResearchUnavailable):module.snapshot()
   module._saved.cache_clear();module.snapshot()
if __name__=='__main__':unittest.main()
