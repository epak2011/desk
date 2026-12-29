import importlib.util,unittest
from pathlib import Path
p=Path(__file__).resolve().parents[1]/'scripts/tqqq_timing/run.py'
spec=importlib.util.spec_from_file_location('timing_run',p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class TqqqTimingTests(unittest.TestCase):
    def test_condition_boundaries_nonoverlapping(self):
        self.assertEqual([m.classify(v) for v in [-5.01,-5,0,5,5.01]],['negative','flat','flat','flat','positive'])
    def test_trailing_high_expires_and_requires_warmup(self):
        self.assertEqual(m.trailing_drawdowns([100,80,70,90],3)[:2],[None,None])
        self.assertAlmostEqual(m.trailing_drawdowns([100,80,70,90],3)[-1],0)
    def test_next_session_and_already_active_policy(self):
        dd=[0,-.1,0,-.2]
        self.assertEqual(m.first_fill(dd,1,3,10),(2,1))
        self.assertEqual(m.first_fill(dd,2,3,10),(2,1))
        self.assertEqual(m.first_fill(dd,1,3,20),(None,None))
    def test_never_trigger_cash_and_open_fill(self):
        days=['2020-01-02','2020-01-03','2020-01-06']
        f={days[0]:{'open':100,'close':90},days[1]:{'open':110,'close':80},days[2]:{'open':90,'close':120}}
        self.assertEqual(m.account(days,f,0,2,None)['ending'],10000)
        r=m.account(days,f,0,2,1)
        self.assertAlmostEqual(r['ending'],10000*120/110)
        self.assertAlmostEqual(r['drawdown_pct'],(80/110-1)*100)
        self.assertTrue(r['ever_below_initial']);self.assertEqual(r['recovery_days'],3)
    def test_calendar_horizon_must_mature(self):
        days=['2020-01-02','2021-01-04']
        self.assertEqual(m.endpoint(days,0,1),0) # anniversary falls before next available observation
        self.assertIsNone(m.endpoint(days,0,3))
    def test_missing_prior_calendar_year_not_partial_substitute(self):
        f={'2020-02-03':{'close':100},'2020-12-31':{'close':110},'2021-01-04':{'close':100},'2021-12-31':{'close':120}}
        self.assertIsNone(m.prior_return(f,2020));self.assertAlmostEqual(m.prior_return(f,2021),(120/110-1)*100)
    def test_served_saved_evidence_and_scoped_api(self):
        import tqqq_timing
        from fastapi.testclient import TestClient
        from api_service import app
        c=TestClient(app);d=c.get('/v1/strategies/tqqq-timing').json()
        self.assertEqual(d['study_id'],'tqqq_entry_timing_v1');self.assertNotIn('pullback_cohorts',d)
        response=c.get('/v1/strategies/tqqq-timing/cohorts?basis=QQQ&horizon=5&threshold=10&era=all')
        self.assertEqual(response.status_code,200);r=response.json()
        self.assertEqual(len(r['rows']),132)
        self.assertTrue(all(x['threshold']==10 and x['horizon']==5 for x in r['rows']))
        self.assertEqual(c.get('/v1/strategies/tqqq-timing/cohorts?threshold=11').status_code,422)
