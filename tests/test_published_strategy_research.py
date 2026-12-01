import unittest
import numpy as np
from fastapi.testclient import TestClient
from api_service import app
import published_strategy_research as p
from strategy_research import ResearchUnavailable

class PublishedResearchTests(unittest.TestCase):
 def test_public_api_parity_and_summary_excludes_detailed_ledgers(self):
  c=TestClient(app);d=c.get('/v1/strategies/published-research').json();self.assertEqual(d,p.snapshot());self.assertEqual(len(d['protocol']['strategies']),5);self.assertFalse(d['eligible_to_implement'])
  for w in d['windows']:
   for r in w['results']:
    self.assertNotIn('ledger',r)
    self.assertAlmostEqual(np.prod([1+a['return_pct']/100 for a in r['annual']])*10000,r['final_value'],places=5)
  self.assertEqual(c.get('/v1/strategies/published-research/detail',params={'strategy':'bad'}).status_code,422)
  self.assertEqual(c.get('/v1/strategies/published-research/detail',params={'window':'best'}).status_code,422)
 def test_detail_scope_counts_and_executable_allocations(self):
  c=TestClient(app)
  for w in ['common','early','later']:
   for s in ['faber','dual','sector','volatility','risk_parity']:
    d=c.get('/v1/strategies/published-research/detail',params={'strategy':s,'window':w}).json();self.assertEqual(d,p.detail(s,w));r=d['result']
    for a in r['ledger']:
     self.assertLess(a['signal'],a['execution']);self.assertGreaterEqual(a['cash_weight'],0);self.assertAlmostEqual(sum(a['weights'].values())+a['cash_weight'],1)
    for groups in r['rolling'].values():
     for group in groups:
      self.assertEqual(len(group['ledger']),group['cohorts']);gaps=[v['gap_pp'] for v in group['ledger']]
      self.assertEqual([sum(v>.01 for v in gaps),sum(abs(v)<=.01 for v in gaps),sum(v<-.01 for v in gaps)],[group['better'],group['same'],group['worse']])
 def test_immutable_digest_fails_closed(self):
  from unittest.mock import patch
  p._saved.cache_clear()
  with patch('pathlib.Path.read_bytes',return_value=b'corrupt'):
   with self.assertRaises(ResearchUnavailable):p.snapshot()
  p._saved.cache_clear()
if __name__=='__main__':unittest.main()
