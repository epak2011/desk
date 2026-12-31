"""Complete fixed-rule history; independent lot accounting, all scopes, no optimization."""
from pathlib import Path
import importlib.util,json,hashlib
import numpy as np,pandas as pd
R=Path.cwd();O=R/'outputs/january-baskets-2000s'
spec=importlib.util.spec_from_file_location('stress',R/'work/january-historical-extension/stress_2000s_core.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
files=['work/january-historical-extension/complete_stress.py','work/january-historical-extension/stress_2000s_core.py','outputs/january-baskets-2000s/additional-listing-facts.json','outputs/january-baskets-2000s/ranking-source-bounds.json','outputs/january-baskets-2000s/corporate-event-facts.json','outputs/january-baskets-2000s/crsp-signed-prices-selected.csv.gz','outputs/historical-coverage-review/candidate/prices.parquet','outputs/historical-coverage-review/candidate/membership_intervals.parquet']
freeze=dict(date='2026-11-25',policy=dict(cap_pct=200,strict_ceiling=True,baskets=[1,3,5,10],fill='first January session close',initial=10000,deposits=0,costs=0,taxes=0,cash_yield=0),files={p:hashlib.sha256((R/p).read_bytes()).hexdigest() for p in files})
(O/'complete-freeze.json').write_text(json.dumps(freeze,indent=2)+'\n')
d=m.load_inputs();ev=json.loads((O/'corporate-event-facts.json').read_text());event={e['security']:e for e in ev};cal=d['cal'];A=d['a'];C=d['cl'];results=[];sels=[];audits=[];checks=[];journals=[];annual=[]
# Independent one-lot terminal value using wealth ratios and contractual entitlements.
def terminal(t,entry,last,warrant):
 name=d['names'][t];e=event.get(name)
 if not e or not(entry<=cal.searchsorted(pd.Timestamp(e['date']))<=last):return A[last,t]/A[entry,t]
 j=cal.searchsorted(pd.Timestamp(e['date']));nominal=A[j-1,t]/A[entry,t]/C[j-1,t];v=nominal*(e['cash']+e.get('warrants',0)*e.get('warrant_'+warrant,0))
 if e['ratio']:
  k=d['idx'][e['successor']];actual=e.get('successor_nominal_close',C[j,k]*e.get('successor_close_multiplier',1));v+=nominal*e['ratio']*actual*A[last,k]/A[j,k]
 return v
scopes=[(y,y) for y in range(2000,2026)]+[(2000,2002),(2003,2007),(2007,2009),(2000,2009),(2010,2025),(2000,2025)]
for n in [1,3,5,10]:
 picks,q,s,a=m.selections(d,n,200);sels+=s;audits+=a
 for start,end in scopes:
  for warrant in (['mid','low','high'] if end>=2012 and start<=2012 else ['mid']):
   row=dict(n=n,start=start,end=end,cap=200,fill='close',warrant=warrant)
   try:
    out,daily,journal,components=m.replay(d,start,end,n,200,'close',picks,q,ev,warrant,save_components=True)
    # At each January liquidation use that day's mark, rather than previous Dec close.
    wealth=10000.
    for y in range(start,end+1):
     first=cal.searchsorted(pd.Timestamp(y,1,1));last=(cal.searchsorted(pd.Timestamp(y+1,1,1)) if y<end else cal.searchsorted(pd.Timestamp(y+1,1,1))-1)
     ratios=[terminal(t,first,last,warrant) for t in picks[y]];assert np.isfinite(ratios).all();wealth*=float(np.mean(ratios))
    assert np.isclose(wealth,out['final_value'],rtol=1e-10),(n,start,end,warrant,wealth,out)
    comp=pd.DataFrame(components).groupby('date').value.sum().reindex(daily.date).to_numpy();assert np.allclose(comp,daily.value,rtol=1e-10)
    checks.append(dict(n=n,start=start,end=end,warrant=warrant,independent_endpoint=wealth,ledger_endpoint=out['final_value'],components_match=True))
    row.update(status='completed_conditional_source',**out)
    if warrant=='mid':
     daily.to_csv(O/f'daily-top{n}-{start}-{end}-close.csv.gz',index=False,compression={'method':'gzip','mtime':0})
     journals += [dict(n=n,start=start,end=end,**j) for j in journal]
     if (start,end)==(2000,2025):
      daily['year']=pd.to_datetime(daily.date).dt.year;prev=10000.;prevspy=10000.
      for y,g in daily.groupby('year'):
       nav=g.value.iloc[-1];spy=g.spy_value.iloc[-1];annual.append(dict(n=n,year=y,return_pct=100*(nav/prev-1),spy_return_pct=100*(spy/prevspy-1),ending_value=nav,spy_ending_value=spy));prev=nav;prevspy=spy
   except m.Unavailable as e:row.update(status='withheld',reason=str(e))
   results.append(row);print(n,start,end,warrant,row['status'],row.get('reason',''),flush=True)
pd.DataFrame(results).to_csv(O/'complete-results.csv',index=False);pd.DataFrame(sels).to_csv(O/'selection-qualification.csv',index=False);pd.DataFrame(audits).to_csv(O/'ranking-adjudications.csv',index=False);pd.DataFrame(journals).to_csv(O/'event-journal.csv',index=False);pd.DataFrame(annual).to_csv(O/'continuous-annual-returns.csv',index=False)
# Preserve 2010-2025 previously reported results on exactly matching assumptions.
prior=pd.concat([pd.read_csv(R/'outputs/january-baskets-longer/results.csv'),pd.read_csv(R/'outputs/january-top-three/results.csv')]);current=pd.DataFrame(results);reg=[]
for r in current[current.warrant.eq('mid')&current.start.ge(2010)&current.status.str.startswith('completed')].itertuples():
 old=prior[(prior.n==r.n)&(prior.cap==200)&(prior.start==r.start)&(prior.end==r.end)&prior.fill.eq('close')&prior.warrant.eq('mid')&prior.status.eq('completed')]
 if len(old):
  delta=r.final_value-old.iloc[0].final_value;reg.append(dict(n=r.n,start=r.start,end=r.end,delta=delta));assert abs(delta)<.001,(r.n,r.start,r.end,delta)
sha=hashlib.sha256((R/'work/trading-desk/research_artifacts/strategies-v1.json.gz').read_bytes()).hexdigest();assert sha=='acf9b0d7eb6cab4c67b42a04529ae371681179cece00940e0f8b57eefd1804a0'
(O/'complete-verification.json').write_text(json.dumps(dict(completed_checks=checks,prior_result_regressions=reg,production_artifact_sha256=sha,scope='Conditional source and membership quality; complete accounting replay, not global historical vendor certification.'),indent=2)+'\n')
print(current[(current.start==2000)&current.end.isin([2009,2025])].to_string(index=False))
