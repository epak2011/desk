import csv, gzip, io, math, unittest
from pathlib import Path
from fastapi.testclient import TestClient
from api_service import app
import january_comparison as j
import momentum_research

EVIDENCE=Path(__file__).resolve().parents[1]/'research_artifacts'/'january-fresh-evidence'

def _curve(name):
 return list(csv.DictReader(io.StringIO(gzip.decompress((EVIDENCE/name).read_bytes()).decode())))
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
 def test_legacy_results_stay_the_december_close_rebase(self):
  d=j.comparison(2020,2025)
  self.assertEqual(d['results_interpretation'],'continuing_account_december_close_rebase')
  self.assertEqual(d['legacy']['interpretation'],'continuing_account_december_close_rebase')
  self.assertEqual([r['id'] for r in d['results']],j.IDS)
  self.assertEqual(d['results'],d['legacy']['results'])
  self.assertEqual(d['results'][0]['points'][0],{'date':'2019-12','value':10000})
  expected={'top1':148892.37519154,'top3':66196.78611501,'top5':50533.75875507,'SPY':23120.57383967,'QQQ':29943.74368255}
  for r in d['results']:self.assertAlmostEqual(r['final_value'],expected[r['id']],places=6)
 def test_fresh_2020_2025_matches_saved_curves_and_withholds_qqq(self):
  d=j.comparison(2020,2025);fresh=d['fresh']
  self.assertTrue(fresh['available']);self.assertFalse(fresh['complete_five_account_comparison']);self.assertTrue(fresh['partial_comparison'])
  self.assertFalse(d['complete_fresh_comparison']);self.assertFalse(fresh['cash_and_holdings_reconciled']);self.assertFalse(fresh['supplemental_prices_used'])
  self.assertEqual([r['id'] for r in fresh['results']],j.FRESH_IDS)
  self.assertNotIn('QQQ',[r['id'] for r in fresh['results']])
  self.assertEqual(fresh['withheld_accounts'][0]['id'],'QQQ')
  curves={'top1':_curve('daily-top1-2020-2025-close.csv.gz'),'top3':_curve('daily-top3-2020-2025-close.csv.gz'),'top5':_curve('daily-top5-2020-2025-close.csv.gz')}
  self.assertEqual([r['spy_value'] for r in curves['top1']],[r['spy_value'] for r in curves['top3']])
  self.assertEqual([r['spy_value'] for r in curves['top1']],[r['spy_value'] for r in curves['top5']])
  endings={'top1':float(curves['top1'][-1]['value']),'top3':float(curves['top3'][-1]['value']),'top5':float(curves['top5'][-1]['value']),'SPY':float(curves['top1'][-1]['spy_value'])}
  self.assertAlmostEqual(endings['top1'],139067.30406029863,places=6)
  self.assertAlmostEqual(endings['top3'],63280.26635763872,places=6)
  self.assertAlmostEqual(endings['top5'],48937.840507141984,places=6)
  self.assertAlmostEqual(endings['SPY'],22919.625153117355,places=6)
  for r in fresh['results']:
   self.assertEqual(r['points'][0]['date'],'2020-01-02');self.assertAlmostEqual(r['points'][0]['value'],10000,places=6)
   self.assertAlmostEqual(r['final_value'],endings[r['id']],places=6)
   self.assertEqual(r['drawdown_basis'],'daily');self.assertEqual(len(r['annual']),6)
   self.assertTrue(r['comparisons']['QQQ']['withheld']);self.assertEqual(r['comparisons']['QQQ']['years'],0)
   balance=10000
   for a in r['annual']:balance*=1+a['return_pct']/100
   self.assertAlmostEqual(balance,r['final_value'],places=6)
  self.assertNotAlmostEqual(fresh['results'][-1]['final_value'],23120.57383967,places=2)
  self.assertFalse((EVIDENCE/'SPY.csv').exists());self.assertFalse((EVIDENCE/'QQQ.csv').exists())
 def test_fresh_single_years_2020_through_2025_match_saved_curves(self):
  for year in range(2020,2026):
   d=j.comparison(year,year);fresh=d['fresh']
   self.assertTrue(fresh['available']);self.assertEqual(fresh['scope']['complete_years'],1)
   for n,account in [(1,'top1'),(3,'top3'),(5,'top5')]:
    rows=_curve(f'daily-top{n}-{year}-{year}-close.csv.gz')
    got=next(r for r in fresh['results'] if r['id']==account)
    self.assertEqual(got['points'][0]['date'],rows[0]['date']);self.assertAlmostEqual(got['final_value'],float(rows[-1]['value']),places=6)
    self.assertEqual(len(got['annual']),1);self.assertAlmostEqual(got['annual'][0]['return_pct'],100*(float(rows[-1]['value'])/10000-1),places=6)
   spy=next(r for r in fresh['results'] if r['id']=='SPY')
   rows=_curve(f'daily-top1-{year}-{year}-close.csv.gz')
   self.assertAlmostEqual(spy['final_value'],float(rows[-1]['spy_value']),places=6)
   self.assertNotIn('QQQ',[r['id'] for r in fresh['results']])
 def test_unsupported_windows_and_ytd_do_not_invent_a_fresh_series(self):
  for lo,hi in [(2019,2025),(2020,2024),(2021,2025),(2001,2025)]:
   d=j.comparison(lo,hi)
   self.assertEqual([r['id'] for r in d['results']],j.IDS)
   self.assertFalse(d['fresh']['available']);self.assertEqual(d['fresh']['results'],[])
   self.assertTrue(d['fresh']['qqq_withheld'])
  ytd=j.comparison(period='ytd')
  self.assertTrue(ytd['scope']['partial']);self.assertEqual(ytd['scope']['complete_years'],0)
  self.assertEqual([r['id'] for r in ytd['results']],j.IDS)
  self.assertFalse(ytd['fresh']['available']);self.assertEqual(ytd['fresh']['results'],[])
  for r in ytd['results']:self.assertIsNone(r['cagr_pct'])
 def test_ytd_metadata_keeps_the_january_close_execution_convention(self):
  ytd=j.comparison(period='ytd')
  self.assertEqual(ytd['results_interpretation'],'partial_year_first_january_close')
  self.assertNotEqual(ytd['results_interpretation'],'continuing_account_december_close_rebase')
  self.assertIsNone(ytd['legacy'])
  self.assertIn('first January close', ytd['results_label'])
  self.assertNotEqual(ytd['results_label'], j.comparison(2020,2025)['results_label'])
  self.assertIn('first January close', ytd['scope']['note'])
  for r in ytd['results']:
   self.assertEqual(r['points'][0]['date'],'2026-01-02');self.assertEqual(r['points'][0]['value'],10000)
  history=j.comparison(2020,2025)
  self.assertEqual(history['results_interpretation'],'continuing_account_december_close_rebase')
  self.assertEqual(history['legacy']['interpretation'],'continuing_account_december_close_rebase')
 def test_fresh_curves_require_matching_dates_including_embedded_spy(self):
  curves={account:_curve(name) for account,name in [('top1','daily-top1-2020-2025-close.csv.gz'),('top3','daily-top3-2020-2025-close.csv.gz'),('top5','daily-top5-2020-2025-close.csv.gz')]}
  dates=[r['date'] for r in curves['top1']]
  for account in ['top1','top3','top5']:
   self.assertEqual([r['date'] for r in curves[account]],dates)
   self.assertTrue(all('spy_value' in r for r in curves[account]))
  self.assertEqual(j._require_aligned_curves(curves),dates)
  for account in ['top1','top3','top5']:
   self.assertEqual([r['date'] for r in curves[account] if 'spy_value' in r],dates)
  shifted=[dict(r) for r in curves['top3']]
  shifted[1]=dict(shifted[1],date='2099-01-06')
  self.assertEqual([r['spy_value'] for r in shifted],[r['spy_value'] for r in curves['top1']])
  self.assertNotEqual([r['date'] for r in shifted if 'spy_value' in r],dates)
  with self.assertRaises(ValueError):
   j._require_aligned_curves({**curves,'top3':shifted})
if __name__=='__main__':unittest.main()
