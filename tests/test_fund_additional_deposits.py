import unittest
from fund_simulator import FundRequest, simulate, _account, _cash_flows

class AdditionalDepositsTests(unittest.TestCase):
    def test_same_money_and_closed_form_with_initial_plus_monthly(self):
        d=simulate(FundRequest(start='2024-01-15',end='2024-04-30',amount=10000,contribution_amount=500,contribution_frequency='monthly'),completed_years_only=True)
        self.assertEqual(d['cash_flows'][0],{'date':'2024-01-16','amount':10000,'kind':'initial'})
        self.assertEqual([f['date'] for f in d['cash_flows'][1:]],['2024-02-01','2024-03-01','2024-04-01'])
        self.assertTrue(all(r['contributions']==11500 and r['purchases']==4 for r in d['results']))
        self.assertTrue(all(r['years_spy']['denominator']==0 for r in d['results']))

    def test_flat_prices_deposits_are_not_returns(self):
        dates=['2024-01-15','2024-02-01','2024-03-01']
        r=_account(dates,[[100.]*4]*3,[1,0,0,0],10000,'lump_sum','lump_sum',500,'monthly')
        self.assertEqual(r['final_value'],11000)
        self.assertEqual(r['profit'],0)
        self.assertEqual(r['total_return_pct'],0)
        self.assertEqual(r['max_drawdown_pct'],0)

    def test_yearly_deposit_is_next_january_not_start_day(self):
        dates=['2023-06-15','2023-07-03','2024-01-02','2024-02-01','2025-01-02']
        self.assertEqual(_cash_flows(dates,10000,'lump_sum',2000,'annual'),[10000,0,2000,0,2000])

    def test_closed_form_accounts_and_legacy_request_unchanged(self):
        dates=['2024-01-02','2024-02-01','2024-03-01']
        r=_account(dates,[[100.]*4,[200.]*4,[400.]*4],[1,0,0,0],10000,'lump_sum','lump_sum',1000,'monthly')
        self.assertEqual(r['final_value'],10000*4+1000*2+1000)
        self.assertEqual(r['contributions'],12000)
        self.assertEqual(r['total_return_pct'],300)
        d=simulate(FundRequest())
        self.assertNotIn('contribution_frequency',d['request'])
        self.assertNotIn('cash_flows',d)

    def test_invalid_combined_requests_fail_closed(self):
        for kwargs in [dict(contribution_amount=50),dict(contribution_frequency='annual'),dict(contribution_amount=50,contribution_frequency='weekly'),dict(funding='recurring',contribution_amount=50,contribution_frequency='monthly')]:
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):simulate(FundRequest(**kwargs))

    def test_public_current_api_preserves_deposit_contract(self):
        from fastapi.testclient import TestClient
        from api_service import app
        c=TestClient(app)
        payload=dict(start='2024-01-15',end='2024-04-30',amount=10000,contribution_amount=500,contribution_frequency='monthly')
        response=c.post('/v1/strategies/funds/compare-current',json=payload)
        self.assertEqual(response.status_code,200)
        d=response.json()
        self.assertEqual(d['request']['contribution_frequency'],'monthly')
        self.assertEqual(sum(f['amount'] for f in d['cash_flows']),11500)
        self.assertTrue(all(r['contributions']==11500 for r in d['results']))
        payload['funding']='recurring'
        self.assertEqual(c.post('/v1/strategies/funds/compare-current',json=payload).status_code,422)
