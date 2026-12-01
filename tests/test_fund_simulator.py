import math
import unittest
from fastapi.testclient import TestClient
from api_service import app
from fund_simulator import FundRequest, simulate, _prices
from etf_research import snapshot

class FundSimulatorTests(unittest.TestCase):
    def test_expenses_are_disclosed_without_double_charging_returns(self):
        d=simulate(FundRequest(weights={'QQQ':50,'TQQQ':50}))
        r=d['results'][-1]
        self.assertAlmostEqual(r['purchase_mix_gross_expense_pct'],.56)
        self.assertAlmostEqual(r['illustrative_gross_cost_per_10000'],56)
        self.assertEqual(d['expenses']['checked'],'2026-12-01')
        self.assertIn('September 30, 2026',d['expenses']['funds'][-1]['note'])
        prices,_=_prices()
        expected=5000*prices['prices'][-1][1]/prices['prices'][0][1]+5000*prices['prices'][-1][3]/prices['prices'][0][3]
        self.assertAlmostEqual(r['final_value'],expected)

    def test_lump_sum_closed_form_and_scaling(self):
        d=simulate(FundRequest())
        prices,_=_prices()
        self.assertEqual(len(d['results']),10)
        self.assertEqual(d['partial_years'],[])
        for r in d['results']:
            expected=10000*sum(r['weights'][t]*prices['prices'][-1][i]/prices['prices'][0][i] for i,t in enumerate(prices['tickers']))
            self.assertAlmostEqual(r['final_value'],expected,places=7)
            self.assertEqual(r['contributions'],10000)
            self.assertEqual(r['purchases'],1)
        doubled=simulate(FundRequest(amount=20000))
        for a,b in zip(d['results'],doubled['results']):
            self.assertAlmostEqual(b['final_value'],2*a['final_value'])
            self.assertAlmostEqual(b['total_return_pct'],a['total_return_pct'])

    def test_recurring_matches_all_original_saved_accounts(self):
        d=simulate(FundRequest(funding='recurring',amount=1000))
        for a,b in zip(d['results'],snapshot()['windows'][0]['results']):
            for key in ['final_value','max_drawdown_pct','mean_year_pct','median_year_pct']:
                self.assertTrue(math.isclose(a[key],b[key],abs_tol=1e-7),key)

    def test_dates_weights_and_partial_years(self):
        d=simulate(FundRequest(start='2022-01-08',end='2023-12-26',weights={'SPY':50,'QQQ':50}))
        self.assertEqual(d['start'],'2022-01-10')
        self.assertEqual(d['partial_years'],[2022,2023])
        for kwargs in [{'weights':{'QQQ':99}},{'weights':{'BAD':100}},{'start':'2000-01-01'},{'end':'2010-01-01'},{'funding':'unknown'}]:
            with self.assertRaises(ValueError):simulate(FundRequest(**kwargs))

    def test_api_rejects_invalid_and_serves_exact_inputs(self):
        c=TestClient(app)
        for payload in [{'amount':-10},{'amount':'NaN'},{'weights':{'QQQ':101}},{'unknown':1}]:
            self.assertEqual(c.post('/v1/strategies/funds/compare',json=payload).status_code,422)
        r=c.post('/v1/strategies/funds/compare',json={'amount':10000,'start':'2021-01-04','end':'2025-12-31','weights':{'QQQ':100}})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()['request']['amount'],10000)

if __name__=='__main__':unittest.main()
