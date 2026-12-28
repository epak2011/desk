"""Apply the declared PM interpretation to completed current-source app tapes."""
import sys,json,gzip,hashlib,time,csv
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor,as_completed
import numpy as np,pandas as pd
R=Path(__file__).resolve().parents[2];W=R/'work';O=R/'outputs/app-historical-fidelity';D=W/'extended-rule-replay-2000-2026'
sys.path[:0]=[str(Path(__file__).parent),str(W/'trading-desk')]
import validation_backtest as adapter,decision_contract
from execution import receipt,new_book,plan,advance
from annual import annual
MODES=['APP_FIXED','UNAMBIGUOUS_CONTROL','ENTRY_HOLD']
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,x):
 p.parent.mkdir(parents=True,exist_ok=True);t=p.with_suffix('.tmp');t.write_text(json.dumps(x,separators=(',',':'),default=str,allow_nan=False));t.replace(p)
def identity(ticker):
 paths=[Path(__file__),Path(__file__).with_name('execution.py'),O/'execution-interpretation-v1.md',O/'conditional-usefulness-protocol.md',Path(__file__).with_name('annual.py'),O/'app-eligibility-amendment.md',O/'frozen-identity.json',O/'stocks-app50'/f'{ticker}.json',R/'outputs/extended-current-rules-comparison/cash-factors.csv']
 return {str(p.relative_to(R)):sha(p) for p in paths}
def simulate(ticker):
 report=json.loads((O/'stocks-app50'/f'{ticker}.json').read_text());dst=O/'replays-app50'/f'{ticker}.json';ident=identity(ticker)
 if dst.exists():old=json.loads(dst.read_text());assert old['identity']==ident;return ticker
 if report['status']!='included':save(dst,dict(ticker=ticker,identity=ident,status='excluded',reason=report['reason']));return ticker
 source=D/'provider'/f'{ticker}.csv';assert sha(source)==report['source_sha256'];stock,_=adapter.prepare_frame(adapter.load_provider(source));path=O/'tapes-app50'/f'{ticker}.jsonl.gz';assert sha(path)==report['tape_sha256']
 with gzip.open(path,'rt') as f:records=[json.loads(line) for line in f]
 dates=[r['session'] for r in records];cal=adapter.load_provider(D/'provider/SPY.csv').index
 assert dates[0]==str(cal[cal.get_loc(pd.Timestamp(dates[1]))-1].date())
 cash=pd.read_csv(R/'outputs/extended-current-rules-comparison/cash-factors.csv').set_index('session').to_dict('index')
 receipts=[receipt(ticker,r['state'],r['session']) for r in records]
 # Capture the actual worker trigger-summary step absent from the preliminary raw-core receipt.
 contract_rows=[];consistency=[]
 for r,rec in zip(records,receipts):
  d=r['session'];s=r['state'];assert rec['action']==decision_contract.normalize_action(s['action'])
  issues=decision_contract.receipt_consistency(ticker,{'receipt':rec,'rule_output':{**s,'rule_engine_version':'rules-2026.08-d'}})
  if issues:consistency.append({'session':d,'mismatches':issues})
  contract_rows.append({'ticker':ticker,'session':d,'action':rec['action'],'entry_size':rec.get('entry_size'),'price':rec['price'],'trigger_price':rec['trigger']['price'],'invalidation_price':rec['invalidation']['price'],'target1':s.get('t1'),'target2':s.get('t2'),'confidence':rec.get('confidence'),'hypothetical_receipt_id':rec['receipt_id'],'consistency_mismatches':len(issues),'trigger_text':rec['trigger']['text']})
 pd.DataFrame(contract_rows).to_csv(O/'contracts-app50'/f'{ticker}.csv.gz',index=False,compression={'method':'gzip','mtime':0})
 rows=[];curves=[];trades=[];advice=[];cancels=[];raises=[];benchchecks=0
 for cm in ['lagged_yield','zero_yield']:
  books={m:new_book() for m in MODES};se=records[0]['state'];sr=receipts[0]
  for mode in MODES:books[mode],_=plan(books[mode],ticker,se,sr,dates[0],mode)
  hq=0.;hc=100000.;holding=[];eqs={m:[] for m in MODES};traces={m:[] for m in MODES};gaps=[];days=[]
  for i,(r,rec) in enumerate(zip(records[1:],receipts[1:])):
   d=r['session'];v=stock.loc[d];bar=(float(v.Open),float(v.Close),float(v['Stock Splits']) or 1.,float(v.Dividends));op,cl,sp,dv=bar
   gap=cash[d]['cash_gap'] if i and cm=='lagged_yield' else 1.;day=cash[d]['cash_day'] if cm=='lagged_yield' else 1.;gaps.append(gap);days.append(day)
   if i==0:hq=25000/op;hc=75000.
   else:hq*=sp;hc+=hq*dv
   hc*=gap*day;holding.append(hq*cl+hc)
   for mode in MODES:
    books[mode]=advance(books[mode],bar,d,gap,day);p=books[mode];eqs[mode].append(p['equity']);traces[mode].append({'shares':p['shares'],'cash':p['cash'],'average_entry':p['average_entry'],'stop':p['stop'],'target':p['target'],'trimmed':p['trimmed']})
    p,read=plan(p,ticker,r['state'],rec,d,mode);books[mode]=p
    if cm=='lagged_yield':advice.append({'ticker':ticker,'session':d,'mode':mode,'entry_action':rec['action'],'holding_action':read.get('action') if read else 'Flat','shares':p['shares'],'average_entry':p['average_entry'],'saved_stop':p['stop'],'saved_target':p['target'],'pending_kind':(p['pending'] or {}).get('kind')})
  # Vectorized share/dividend accounting independently reconciles the25%holding control.
  b=stock.loc[dates[1:]];splits=b['Stock Splits'].replace(0.,1.).to_numpy();splits[0]=1.;q=25000/float(b.Open.iloc[0])*np.cumprod(splits);growth=np.cumprod(np.asarray(gaps)*days);div=q*b.Dividends.to_numpy();div[0]=0.;cashcalc=(75000.+np.cumsum(div/growth*np.asarray(gaps)*days))*growth
  assert np.allclose(holding,q*b.Close.to_numpy()+cashcalc,rtol=1e-11,atol=2e-6);benchchecks+=len(holding)
  for mode in ['HOLD_ALLOWED']+MODES:
   eq=holding if mode=='HOLD_ALLOWED' else eqs[mode];p=books.get(mode);a=np.r_[100000.,eq];dd=float((a/np.maximum.accumulate(a)-1).min()*100)
   exposure=np.mean([((eq[i]-traces[mode][i]['cash'])/eq[i]) for i in range(len(eq))])*100 if p else np.mean([q[i]*float(b.Close.iloc[i])/eq[i] for i in range(len(eq))])*100
   rows.append({'ticker':ticker,'cash_model':cm,'mode':mode,'start':dates[1],'end':dates[-1],'sessions':len(eq),'common_2021_start':dates[1]=='2021-01-04','return_pct':eq[-1]/1000-100,'hold_return_pct':holding[-1]/1000-100,'gap_vs_hold_account_pp':(eq[-1]-holding[-1])/1000,'gap_normalized_stock_budget_pp':(eq[-1]-holding[-1])/250.,'max_drawdown_pct':dd,'mean_invested_pct':float(exposure),'fills':len(p['fills']) if p else 1,'trims':sum(v['kind']=='trim' for v in p['fills']) if p else 0,'stop_raises':len(p['raises']) if p else 0,'canceled_buys':len(p['cancels']) if p else 0})
   for year in range(2021,2027):
    inds=[i for i,d in enumerate(dates[1:]) if d[:4]==str(year)]
    if not inds:continue
    begin,end=inds[0],inds[-1];prior=eq[begin-1] if begin else 100000.;hp=holding[begin-1] if begin else 100000.;rows.append({'ticker':ticker,'cash_model':cm,'mode':mode,'period':'continuous_calendar_year','year':year,'partial_boundary':dates[begin+1]!=str(cal[cal.year==year][0].date()) or year==2026 or dates[end+1]!=str(cal[cal.year==year][-1].date()),'start':dates[begin+1],'end':dates[end+1],'return_pct':(eq[end]/prior-1)*100,'hold_return_pct':(holding[end]/hp-1)*100,'gap_vs_hold_account_pp':(eq[end]/prior-holding[end]/hp)*100})
   if cm=='lagged_yield':curves.append({'mode':mode,'dates':dates[1:],'equity':eq})
  for mode,p in books.items():
   trades.extend(dict(ticker=ticker,cash_model=cm,mode=mode,**v) for v in p['fills']);cancels.extend(dict(ticker=ticker,cash_model=cm,mode=mode,**v) for v in p['cancels']);raises.extend(dict(ticker=ticker,cash_model=cm,mode=mode,**v) for v in p['raises'])
 ar,at,am,ac=annual(ticker,records,receipts,stock,cash,cal)
 save(dst,dict(annual_rows=ar,annual_trades=at,annual_exclusions=am,annual_independent_holding_marks=ac,ticker=ticker,identity=ident,status='included',paper_interpretation=True,rows=rows,curves=curves,trades=trades,advice=advice,cancels=cancels,raises=raises,worker_consistency=consistency,independent_holding_marks=benchchecks))
 return ticker
def main():
 for d in ['replays-app50','contracts-app50']:(O/d).mkdir(exist_ok=True)
 requested={p.stem for p in (R/'outputs/extended-current-rules-comparison/stocks').glob('*.json')};done=set();start=time.time()
 with ProcessPoolExecutor(max_workers=4) as pool:
  while done!=requested:
   ready=sorted({p.stem for p in (O/'stocks-app50').glob('*.json')}-done)
   if not ready:time.sleep(5);continue
   for f in as_completed([pool.submit(simulate,t) for t in ready]):
    t=f.result();done.add(t);print(len(done),len(requested),t,round(time.time()-start),flush=True);save(O/'simulation-app50-progress.json',{'resolved':len(done),'requested':len(requested),'latest':t,'elapsed_seconds':round(time.time()-start)})
if __name__=='__main__':main()
