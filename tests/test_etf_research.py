import unittest
from fastapi.testclient import TestClient
import etf_research
from api_service import app

class EtfResearchTests(unittest.TestCase):
    def test_public_endpoint_is_canonical_and_research_only(self):
        response = TestClient(app).get('/v1/strategies/funds')
        self.assertEqual(response.status_code,200)
        d = response.json()
        self.assertEqual(d,etf_research.snapshot())
        self.assertIs(d['eligible_to_implement'],False)
        for w in d['windows']:
            self.assertEqual(len(w['results']),18)
            self.assertEqual(len(set(r['contributions'] for r in w['results'])),1)
            for r in w['results']:
                self.assertAlmostEqual(r['profit'],r['final_value']-r['contributions'])
                c=r['years_qqq']
                self.assertEqual(c['better']+c['same']+c['worse'],c['denominator'])
                self.assertAlmostEqual(r['points'][-1]['value'],r['final_value'])

if __name__=='__main__': unittest.main()
