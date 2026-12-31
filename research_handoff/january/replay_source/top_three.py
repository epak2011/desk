from pathlib import Path
import json,hashlib,importlib.util
import pandas as pd,numpy as np
R=Path.cwd();O=R/'outputs/january-top-three';O.mkdir(exist_ok=True)
spec=importlib.util.spec_from_file_location('basket_longer_core',R/'work/january-historical-extension/baskets_longer.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
def main():
 manifest=json.loads((O/'freeze.json').read_text())
 for p,h in manifest['files'].items():assert hashlib.sha256((R/p).read_bytes()).hexdigest()==h,p
 data=m.load_inputs();ev=json.loads((m.O/'corporate-event-facts.json').read_text());picks,qual,ss,aa=m.selections(data,3,200);pd.DataFrame(ss).to_csv(O/'selections.csv',index=False);pd.DataFrame(aa).to_csv(O/'adjudications.csv',index=False);rows=[];js=[];annual=[]
 scopes=sorted({(y,y) for y in range(2010,2026)}|{(2010,2025),(2010,2014),(2015,2025),(2018,2025),(2020,2025)})
 for start,end in scopes:
  for fill in ['open','close']:
   for w in (['mid','low','high'] if fill=='close' and start<=2012<=end else ['mid']):
    scope=dict(n=3,cap=200,start=start,end=end,fill=fill,warrant=w)
    try:
     out,d,j,c=m.replay(data,start,end,3,200,fill,picks,qual,ev,w,save_components=(start==2010 and end==2025 and fill=='close' and w=='mid'));rows.append(dict(**scope,**out,status='completed'));js.extend(dict(**scope,**z) for z in j)
     if start!=end and fill=='close' and w=='mid':d.to_csv(O/f'daily-{start}-{end}.csv.gz',index=False,compression={'method':'gzip','mtime':0})
     if c:
      comp=pd.DataFrame(c);comp.to_csv(O/'components.csv.gz',index=False,compression={'method':'gzip','mtime':0});assert np.allclose(comp.groupby('date').value.sum().reindex(d.date),d.value,rtol=1e-12)
      prev=10000.;sp=10000.
      for y,g in d.groupby(d.date.str[:4]):
       v=g.value.iloc[-1];sv=g.spy_value.iloc[-1];annual.append(dict(year=int(y),return_pct=100*(v/prev-1),spy_return_pct=100*(sv/sp-1)));prev=v;sp=sv
    except m.Unavailable as e:rows.append(dict(**scope,status='withheld',reason=str(e)))
 r=pd.DataFrame(rows);r.to_csv(O/'results.csv',index=False);pd.DataFrame(js).to_csv(O/'event-journal.csv',index=False);a=pd.DataFrame(annual);a.to_csv(O/'continuous-annual-returns.csv',index=False)
 # Independently aggregate3standalone single-name sleeve accounts between annual close rebalances.
 for w in ['mid','low','high']:
  value=10000.
  for year in range(2010,2026):
   cal=data['cal'];entry=cal.searchsorted(pd.Timestamp(year,1,1));exitidx=cal.searchsorted(pd.Timestamp(year+1,1,1)) if year<2025 else len(cal)-1;factors=[]
   for t in picks[year]:
    u=1/data['a'][entry,t];event=next((z for z in ev if z['security']==data['names'][t] and pd.Timestamp(year,1,1)<pd.Timestamp(z['date'])<=cal[exitidx]),None)
    if event:
     j=cal.searchsorted(pd.Timestamp(event['date']));nom=u*data['a'][j-1,t]/data['cl'][j-1,t];v=nom*(event['cash']+event.get('warrants',0)*event.get('warrant_'+w,0))
     if event['ratio']:
      dest=data['idx'][event['successor']];v+=nom*event['ratio']*data['cl'][j,dest]*data['a'][exitidx,dest]/data['a'][j,dest]
    else:v=u*data['a'][exitidx,t]
    factors.append(v)
   value*=sum(factors)/3
  expected=r.query('start==2010 and end==2025 and fill=="close" and warrant==@w').final_value.iloc[0];assert np.isclose(value,expected,rtol=1e-10)
 artifact=R/'work/trading-desk/research_artifacts/strategies-v1.json.gz';assert hashlib.sha256(artifact.read_bytes()).hexdigest()=='acf9b0d7eb6cab4c67b42a04529ae371681179cece00940e0f8b57eefd1804a0'
 out=dict(attempted=len(r),completed=int(r.status.eq('completed').sum()),withheld=int(r.status.eq('withheld').sum()),annual_spy_wins=int((a.return_pct>a.spy_return_pct).sum()),years=len(a),independent_three_sensitivity_endings_reconcile=True,component_path_reconciles=True,production_changed=False,paid_calls=0,source_certified=False);(O/'verification.json').write_text(json.dumps(out,indent=2));print(r.query('start==2010 and end==2025').to_string(index=False));print(json.dumps(out))
if __name__=='__main__':main()
