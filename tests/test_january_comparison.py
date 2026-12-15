import math, unittest
from fastapi.testclient import TestClient
from api_service import app
import january_comparison as j
import momentum_research
class JanuaryComparisonTests(unittest.TestCase):
 def test_named_windows_preserve_all_five_existing_results(self):
  for lo in [2001,2011]:
   d=j.comparison(lo,2025);w=next(w for w in momentum_research.snapshot()['head_to_head'] if w['name']==f'{lo}–2025')
   self.assertEqual([r['id'] for r in d['results']],j.IDS)
   for r in d['results']:
    old=next(v for v in w['results'] if v['id']==r['id']);self.assertAlmostEqual(r['final_value'],old['final_value'],places=6);self.assertAlmostEqual(r['cagr_pct'],old['cagr_pct']);self.assertEqual(r['drawdown_basis'],'daily');self.assertAlmostEqual(r['drawdown_pct'],old['daily_drawdown_pct'])
 def test_custom_years_rebase_every_account_and_compound_independently(self):
  for lo,hi in [(2008,2009),(2010,2014),(2021,2025),(2022,2022)]:
   d=j.comparison(lo,hi)
   for r in d['results']:
    self.assertEqual(r['points'][0]['value'],10000);self.assertEqual(len(r['annual']),hi-lo+1)
    balance=10000
    for a in r['annual']:balance*=1+a['return_pct']/100
    self.assertAlmostEqual(balance,r['final_value'],places=6)
    self.assertEqual(r['drawdown_basis'],'month-end')
    for c in r['comparisons'].values():self.assertEqual(c['better']+c['same']+c['worse'],hi-lo+1)
 def test_ytd_never_counts_a_complete_year(self):
  d=j.comparison(period='ytd');self.assertTrue(d['scope']['partial']);self.assertEqual(d['scope']['end'],'2026-11-23')
  for r in d['results']:self.assertIsNone(r['cagr_pct']);self.assertEqual(r['comparisons']['QQQ']['years'],0)
 def test_invalid_periods_fail_and_api_matches_requested_scope(self):
  c=TestClient(app)
  for query in ['start_year=2025&end_year=2020','start_year=2000','end_year=2026','period=bad']:self.assertEqual(c.get('/v1/strategies/january-winners?'+query).status_code,422)
  d=c.get('/v1/strategies/january-winners?start_year=2010&end_year=2014').json();self.assertEqual(d['scope']['label'],'2010–2014');self.assertEqual(d['initial_capital'],10000);self.assertFalse(d['eligible_to_implement'])
if __name__=='__main__':unittest.main()
