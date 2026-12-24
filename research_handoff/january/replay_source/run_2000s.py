"""Fixed 2000s protocol. Incomplete rankings/actions remain withheld, never silently dropped."""
from pathlib import Path
import importlib.util,json,hashlib
import numpy as np,pandas as pd
R=Path.cwd();O=R/'outputs/january-baskets-2000s'
spec=importlib.util.spec_from_file_location('stress',R/'work/january-historical-extension/stress_2000s_core.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
files=['work/january-historical-extension/run_2000s.py','work/january-historical-extension/stress_2000s_core.py','outputs/january-baskets-2000s/additional-listing-facts.json','outputs/january-baskets-2000s/crsp-signed-prices-selected.csv.gz']
frozen=dict(date='2026-11-25',policy=dict(cap_pct=200,strict_ceiling=True,baskets=[1,3,5,10],fill='first January session close',initial=10000,deposits=0,costs=0,taxes=0,cash_yield=0),files={p:hashlib.sha256((R/p).read_bytes()).hexdigest() for p in files})
(O/'stress-freeze.json').write_text(json.dumps(frozen,indent=2)+'\n')
d=m.load_inputs();results=[];sels=[];audits=[];checks=[]
scopes=[(y,y) for y in range(2000,2010)]+[(2000,2002),(2003,2007),(2007,2009),(2000,2009)]
for n in [1,3,5,10]:
 picks,q,s,a=m.selections(d,n,200);sels+=s;audits+=a
 for start,end in scopes:
  row=dict(n=n,start=start,end=end,cap=200,fill='close')
  try:
   out,daily,journal,components=m.replay(d,start,end,n,200,'close',picks,q,[],save_components=True)
   # Independently reconstruct each year's equal-weight buy/hold endpoints.
   wealth=10000.
   for y in range(start,end+1):
    first=d['cal'].searchsorted(pd.Timestamp(y,1,1));last=d['cal'].searchsorted(pd.Timestamp(y+1,1,1))-1
    ratios=[d['a'][last,t]/d['a'][first,t] for t in picks[y]]
    assert np.isfinite(ratios).all();wealth*=float(np.mean(ratios))
   assert np.isclose(wealth,out['final_value'],rtol=1e-10)
   comp=pd.DataFrame(components).groupby('date').value.sum().reindex(daily.date).to_numpy();assert np.allclose(comp,daily.value,rtol=1e-10)
   checks.append(dict(n=n,start=start,end=end,independent_endpoint=wealth,ledger_endpoint=out['final_value'],components_match=True))
   row.update(status='completed_conditional_source',**out)
   daily.to_csv(O/f'daily-top{n}-{start}-{end}-close.csv.gz',index=False,compression={'method':'gzip','mtime':0})
  except m.Unavailable as e:row.update(status='withheld',reason=str(e))
  results.append(row)
pd.DataFrame(results).to_csv(O/'results.csv',index=False);pd.DataFrame(sels).to_csv(O/'selection-qualification.csv',index=False);pd.DataFrame(audits).to_csv(O/'ranking-adjudications.csv',index=False)
(O/'stress-verification.json').write_text(json.dumps(dict(completed_checks=checks,production_artifact_sha256=hashlib.sha256((R/'work/trading-desk/research_artifacts/strategies-v1.json.gz').read_bytes()).hexdigest(),warning='No corporate-event assumptions added. Held-history gaps and unresolved rankings withhold the entire scope.'),indent=2)+'\n')
z=pd.DataFrame(results);print(z.to_string(index=False))
