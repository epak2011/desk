"""Independent fill-ledger accounting and source-advice verification, not a new policy."""
import sys,json,gzip
from pathlib import Path
import numpy as np,pandas as pd
R=Path(__file__).resolve().parents[2];W=R/'work';O=R/'outputs/app-historical-fidelity';D=W/'extended-rule-replay-2000-2026'
sys.path[:0]=[str(Path(__file__).parent),str(W/'trading-desk')]
import validation_backtest as adapter
from position_management import position_management_read
from execution import receipt
def main():
 daily=0;terminal=0;source_advice=0;source_buy=0;returnrows=[]
 cash=pd.read_csv(R/'outputs/extended-current-rules-comparison/cash-factors.csv').set_index('session').to_dict('index')
 paths=sorted((O/'replays-app50').glob('*.json'));assert len(paths)==504
 for path in paths:
  rep=json.loads(path.read_text());t=rep['ticker']
  if rep['status']!='included':continue
  stock,_=adapter.prepare_frame(adapter.load_provider(D/'provider'/f'{t}.csv'))
  curves={r['mode']:r for r in rep['curves']};dates=curves['APP_FIXED']['dates'];byfill={};recstates={}
  if t in ['AAPL','AMD','META','NVDA','PLTR','XOM']:
   with gzip.open(O/'tapes-app50'/f'{t}.jsonl.gz','rt') as f:recstates={r['session']:r['state'] for r in map(json.loads,f)}
  for cm in ['lagged_yield','zero_yield']:
   for mode in ['APP_FIXED','UNAMBIGUOUS_CONTROL','ENTRY_HOLD']:
    fills=[f for f in rep['trades'] if f['cash_model']==cm and f['mode']==mode];bydate={}
    for f in fills:bydate.setdefault(f['execution_open'],[]).append(f)
    q=0.;c=100000.;avg=None;eq=[]
    for i,d in enumerate(dates):
     v=stock.loc[d];sp=float(v['Stock Splits']) or 1.;q*=sp
     if avg is not None:avg/=sp
     c=(c+q*float(v.Dividends))*(cash[d]['cash_gap'] if i and cm=='lagged_yield' else 1.)
     for f in bydate.get(d,[]):
      assert f['decision_close']<d and f['price']==float(v.Open)
      assert abs(f['shares']*f['price']-f['notional'])<2e-6
      if f['side']=='buy':
       if recstates:
        prev=receipt(t,recstates[f['decision_close']],f['decision_close']);assert prev['action'] in ['enter_now','accumulate'];source_buy+=1
       assert q*float(v.Open)+f['notional']<=25000.+1e-6
       nq=q+f['shares'];avg=((avg or 0.)*q+f['notional'])/nq;q=nq;c-=f['notional']
      else:
       assert q+1e-7>=f['shares']
       if f['kind']=='trim':assert abs(f['shares']-q/3)<1e-7
       q-=f['shares'];c+=f['notional']
       if abs(q)<1e-8:q=0.;avg=None
     c*=cash[d]['cash_day'] if cm=='lagged_yield' else 1.;value=c+q*float(v.Close);eq.append(value);assert c>=-1e-6
     if cm=='lagged_yield':assert abs(value-curves[mode]['equity'][i])<2e-6;daily+=1
    row=next(r for r in rep['rows'] if not r.get('period') and r['mode']==mode and r['cash_model']==cm)
    assert abs(eq[-1]/1000-100-row['return_pct'])<2e-6;terminal+=1
  if recstates:
   for a in rep['advice']:
    if a['shares']<=0:assert a['holding_action']=='Flat';continue
    h={'shares':a['shares'],'entry_price':a['average_entry'],'stop_price':a['saved_stop'],'target1_price':a['saved_target'],'source':'holding'}
    s=recstates[a['session']];rr=receipt(t,s,a['session']);actual=position_management_read(h,{**s,'price':rr['price'],'action':rr['action']});assert actual['action']==a['holding_action'];source_advice+=1
  returnrows.append({'ticker':t,'passed':True})
 result={'status':'passed','independent_primary_daily_wallet_marks':daily,'independent_terminal_wallets_both_cash_models':terminal,'source_existing_holder_advice_checks':source_advice,'source_buy_action_checks':source_buy,'stocks':len(returnrows)}
 (O/'wallet-app50-qa.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
if __name__=='__main__':main()
