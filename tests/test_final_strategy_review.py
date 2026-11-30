import gzip,hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import api_service,standalone_research
from strategy_research import ResearchUnavailable
class FinalReviewTests(unittest.TestCase):
 def test_public_review_and_existing_evidence(self):
  c=TestClient(api_service.app);d=c.get('/v1/strategies/validation');self.assertEqual(d.status_code,200);d=d.json();self.assertFalse(d['eligible_to_implement']);self.assertTrue(d['review_complete']);self.assertEqual(d['primary']['wins_top3'],3);self.assertEqual(d['primary']['ties_top3'],15);self.assertEqual(d['primary']['switch_wins'],1);self.assertEqual(d['primary']['switch_years'],3);self.assertEqual(len(d['annual_returns']),21);self.assertEqual(c.get('/v1/strategies/standalone').status_code,200)
 def test_inconsistent_review_is_withheld_even_if_digest_replaced(self):
  with tempfile.TemporaryDirectory() as t:
   p=Path(t);d=standalone_research.review_snapshot();d['scorecard'][0]['mean_year_pct']=500;raw=gzip.compress(json.dumps(d).encode());(p/'january-final-review-v1.json.gz').write_bytes(raw);(p/'january-final-review-v1.manifest.json').write_text(json.dumps({'sha256':hashlib.sha256(raw).hexdigest()}))
   with self.assertRaises(ResearchUnavailable):standalone_research.load_review(p)
 def test_missing_review_keeps_public_error_contract(self):
  with patch('standalone_research.review_snapshot',side_effect=ResearchUnavailable('Unavailable')):
   r=TestClient(api_service.app).get('/v1/strategies/validation');self.assertEqual(r.status_code,503);self.assertEqual(r.json()['error']['code'],'research_unavailable')
 def test_missing_file_withheld(self):
  with tempfile.TemporaryDirectory() as t:
   with self.assertRaises(ResearchUnavailable):standalone_research.load_review(Path(t))
if __name__=='__main__':unittest.main()
