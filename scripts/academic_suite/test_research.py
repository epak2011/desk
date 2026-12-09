import copy,gzip,json,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
import academic_stock_research as research
class AcademicEvidenceTests(unittest.TestCase):
 def test_reference_return_and_totals(self):
  d=research.snapshot();w=next(w for w in d['windows'] if w['id']=='spy');r={r['id']:r for r in w['results']}
  self.assertAlmostEqual(r['SPY']['cagr_pct'],10.7004,delta=.02)
  self.assertEqual(r['momentum']['comparisons']['SPY']['years'],32)
  for window in d['windows']:
   for row in window['results']:
    self.assertEqual(len(row['monthly']),row['months'])
    self.assertEqual(len(row['points']),row['months']+1)
    for c in row['comparisons'].values():
     self.assertEqual(c['better']+c['same']+c['worse'],c['years'])
     for g in c['rolling']:self.assertEqual(g['better']+g['same']+g['worse'],g['cohorts'])
 def test_corrupt_artifact_fails_closed(self):
  research._saved.cache_clear()
  with patch("academic_stock_research.Path.read_bytes",return_value=b"corrupt"):
   with self.assertRaises(research.ResearchUnavailable):research.snapshot()
  research._saved.cache_clear()
 def test_snapshots_are_isolated(self):
  d=research.snapshot();d['windows'].clear();self.assertEqual(len(research.snapshot()['windows']),5)
 def test_no_fabricated_spy_before_inception(self):
  d=research.snapshot()
  for w in d['windows']:
   if w['id'] not in ['spy','recent']:self.assertNotIn('SPY',[r['id'] for r in w['results']])
 def test_author_annual_tables_agree(self):
  for a in research.snapshot()['audit']['annual_source_checks']:self.assertLess(a['maximum_rounding_gap_pp'],.05)
if __name__=='__main__':unittest.main()
