import gzip,json,math,tempfile,unittest
from pathlib import Path
from fastapi.testclient import TestClient
from api_service import app
import strategy_coverage as coverage
import fund_simulator as funds

class CoverageTests(unittest.TestCase):
 def test_snapshots_are_dated_partial_and_controls_reconcile(self):
  d=coverage.snapshot();self.assertEqual(d['latest_fund_session'],'2026-12-11')
  for g in d['groups']:
   self.assertEqual(g['completed_years'],0);self.assertTrue(g['partial_year'])
   for r in g['results']:
    self.assertAlmostEqual(r['final_value'],r['points'][-1]['value'])
    for b in ['SPY','QQQ']:
     c=next(v for v in g['results'] if v['id']==b);self.assertAlmostEqual(r['gap_'+b.lower()+'_pp'],r['total_return_pct']-c['total_return_pct'])
  self.assertEqual(next(g for g in d['groups'] if g['id']=='academic')['end'],'2026-10-31')
  self.assertEqual(next(g for g in d['groups'] if g['id']=='january')['end'],'2026-11-23')
 def test_read_only_api_and_corruption_fail_closed(self):
  r=TestClient(app).get('/v1/strategies/2026-ytd');self.assertEqual(r.status_code,200);self.assertFalse(r.json()['eligible_to_implement'])
  current=TestClient(app).post('/v1/strategies/funds/compare-current',json={'start':'2026-01-02','end':'2026-12-11','weights':{'QQQ':100}});self.assertEqual(current.status_code,200);self.assertEqual(current.json()['completed_years'],[])
  with tempfile.TemporaryDirectory() as p:
   p=Path(p);(p/'strategy-2026-ytd-v1.json.gz').write_bytes(b'bad');(p/'strategy-2026-ytd-v1.manifest.json').write_text('{"sha256":"bad"}')
   with self.assertRaises(coverage.ResearchUnavailable):coverage.load(p)
 def test_partial_year_is_excluded_even_at_end_of_cache(self):
  r=funds.simulate(funds.FundRequest(start='2026-01-02',end='2026-12-11'),completed_years_only=True)
  self.assertEqual(r['partial_years'],[2026]);self.assertEqual(r['completed_years'],[])
  data,_=funds._prices_latest();i=data['dates'].index('2026-01-02')
  for v in r['results']:
   self.assertEqual(v['years_spy']['denominator'],0);self.assertEqual(v['years_qqq']['denominator'],0);self.assertIsNone(v['completed_year_stats']['mean_pct'])
   expected=10000*sum(v['weights'][t]*data['prices'][-1][j]/data['prices'][i][j] for j,t in enumerate(data['tickers']))
   self.assertAlmostEqual(v['final_value'],expected,places=7)
 def test_complete_year_win_counts_and_old_frozen_cache_preserved(self):
  d=funds.simulate(funds.FundRequest(end='2026-12-11'),completed_years_only=True)
  self.assertEqual(d['completed_years'],list(range(2011,2026)));self.assertEqual(d['partial_years'],[2026])
  for r in d['results']:
   self.assertEqual(len(r['annual']),16)
   for key in ['spy','qqq']:
    control=next(c for c in d['results'] if c['name']==key.upper());gaps=[a['return_pct']-b['return_pct'] for a,b in zip(r['annual'],control['annual']) if a['year']<2026]
    self.assertEqual(r['years_'+key]['denominator'],15);self.assertEqual(r['years_'+key]['better'],sum(v>1e-8 for v in gaps))
  old=funds.simulate(funds.FundRequest());self.assertEqual(old['end'],'2025-12-31');self.assertNotEqual(old['price_sha256'],d['price_sha256'])
 def test_ytd_does_not_create_full_horizon_pullback_or_valuation(self):
  d=coverage.snapshot();self.assertTrue({'pullback','valuation','regime','policies'}<={r['id'] for r in d['unavailable']})
if __name__=='__main__':unittest.main()
