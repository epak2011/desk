import gzip,json,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
import momentum_research as research
ROOT=Path(__file__).resolve().parents[5]
class MomentumReviewTests(unittest.TestCase):
 def test_dual_benchmark_counts_and_known_shortlist(self):
  d=research.snapshot()
  for w in d['windows']+d['head_to_head']:
   for r in w['results']:
    for c in r['comparisons'].values():self.assertEqual(c['better']+c['same']+c['worse'],c['years'])
    if r.get('both_wins') is not None and r['id'] not in ['SPY','QQQ']:
     self.assertLessEqual(r['both_wins'],min(r['comparisons'][b]['better'] for b in ['SPY','QQQ']))
  rows={r['id']:r for r in d['head_to_head'][0]['results']};self.assertEqual(rows['top3']['comparisons']['QQQ']['better'],10);self.assertLess(rows['TQQQ']['daily_drawdown_pct'],-80)
 def test_no_qqq_or_leverage_before_actual_history(self):
  d=research.academic_snapshot()
  for w in d['windows']:
   for r in w['results']:
    if r['id']=='QQQ':self.assertGreaterEqual(r['start'],'2000-01')
  long=research.snapshot()['head_to_head'][1];self.assertNotIn('TQQQ',[r['id'] for r in long['results']]);self.assertIn('QQQ',[r['id'] for r in long['results']])
 def test_trend_uses_previous_twelve_months(self):
  d=research.snapshot();baseline=next(w for w in d['windows'] if w['id']=='long')['results'][0]['monthly'];values={r['date']:r['return'] for r in baseline}
  for row in d['trend_ledger'][12:]:
   t=pd.Period(row['month'],freq='M');self.assertEqual(row['latest_signal_month'],str(t-1));past=[values[str(t-i)] for i in range(1,13)];weight=float(np.prod([1+r for r in past])>1);self.assertEqual(weight,row['momentum_weight']);self.assertAlmostEqual(weight*values[str(t)],row['return'])
 def test_monthly_compounding_reconciles_and_snapshots_isolated(self):
  d=research.snapshot()
  for w in d['windows']+d['head_to_head']:
   for r in w['results']:
    result=10000
    for month in r['monthly']:result*=1+month['return']
    self.assertAlmostEqual(result/r['final_value'],1,places=12)
  d['windows'].clear();self.assertEqual(len(research.snapshot()['windows']),4)
 def test_corrupt_saved_evidence_fails_closed(self):
  research._saved.cache_clear()
  with patch('momentum_research.Path.read_bytes',return_value=b'bad'):
   with self.assertRaises(research.ResearchUnavailable):research.snapshot()
  research._saved.cache_clear()
if __name__=='__main__':unittest.main()
