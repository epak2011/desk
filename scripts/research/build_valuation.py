"""Damodaran-inspired annual valuation/rates diagnostic, not ETF execution."""
from pathlib import Path
import json,hashlib,gzip
import numpy as np
import pandas as pd
ROOT=Path.cwd()
OUT=ROOT/'outputs/valuation-rates-study'
PROTOCOL={
 'study_id':'valuation_rates_v1','frozen_before_results':True,
 'question':'Does earnings yield above its past-only interest-rate-implied level help predict subsequent S&P 500 returns?',
 'model':'E/P = intercept + bond yield + (bond yield minus bill yield); OLS fit on years strictly before each signal year.',
 'minimum_training_years':20,'primary_rule':'At year-end, hold equities for the next calendar year only if observed E/P exceeds past-fitted E/P; otherwise hold zero-yield cash.',
 'controls':['Always hold S&P 500','E/P above median of preceding 20 years','E/P minus bond yield above zero'],
 'sensitivity':'Rolling 20-year regression instead of expanding history; realized Treasury-bill return while out of equities.',
 'decision_timing':'Year t inputs select exposure to year t+1; year t+1 return is never a signal input.',
 'limitations':['Annual academic index-return proxy, not executable ETF fills.','Workbook says earnings estimates are preserved as known at year-end; independent archived vintages have not been verified.','No transaction costs or taxes; no fitted trading threshold.','1/3/5-year forecast diagnostics overlap; no independent holdout and no multiple-testing-adjusted inference.'],
}
def fit_signal(history,current,rolling=False):
 h=history[-20:] if rolling else history
 x=np.array([[1,r['bond'],r['bond']-r['bill']] for r in h])
 b=np.linalg.lstsq(x,np.array([r['ep'] for r in h]),rcond=None)[0]
 fitted=float(np.dot([1,current['bond'],current['bond']-current['bill']],b))
 return current['ep']-fitted,[float(v) for v in b],fitted
def main():
 protocol=OUT/'protocol.json'
 if protocol.exists():assert json.loads(protocol.read_text())==PROTOCOL,'Protocol changed after freeze'
 else:protocol.write_text(json.dumps(PROTOCOL,indent=2)+'\n')
 ep=pd.read_excel(OUT/'histimpl.xls',header=6)
 rows=[{'year':int(r['Year']),'ep':float(r['Earnings Yield']),'bond':float(r['T.Bond Rate']),'bill':float(r['T.Bill Rate'])} for _,r in ep.iterrows() if isinstance(r['Year'],(int,float)) and pd.notna(r['Year'])]
 assert [r['year'] for r in rows]==list(range(1960,2026))
 returns=pd.read_excel(OUT/'histretSP.xls',sheet_name='Returns by year',header=19)
 ret={int(r.iloc[0]):{'equity':float(r.iloc[1]),'cash':float(r.iloc[3])} for _,r in returns.iterrows() if isinstance(r.iloc[0],(int,float)) and pd.notna(r.iloc[0]) and 1928<=r.iloc[0]<=2025}
 ledger=[]
 for i,r in enumerate(rows):
  y=r['year'];history=rows[:i]
  if i<20 or y+1 not in ret:continue
  residual,b,fitted=fit_signal(history,r)
  rolling,_,_=fit_signal(history,r,True)
  signals={'rates_expanding':residual>0,'rates_rolling20':rolling>0,'ep_median20':r['ep']>float(np.median([h['ep'] for h in history[-20:]])),'ep_minus_bond':r['ep']>r['bond'],'always_hold':True}
  fwd={str(h):float(np.prod([1+ret[k]['equity'] for k in range(y+1,y+h+1)])-1) for h in [1,3,5] if all(k in ret for k in range(y+1,y+h+1))}
  ledger.append({**r,'return_year':y+1,'training_first':history[0]['year'],'training_last':history[-1]['year'],'training_count':i,'coefficients':b,'fitted_ep':fitted,'residual_pp':residual*100,'signals':signals,'equity_return':ret[y+1]['equity'],'bill_return':ret[y+1]['cash'],'forward_returns':fwd})
 summaries=[]
 for period in [('full',1981,2025),('early',1981,2002),('later',2003,2025)]:
  name,start,end=period;cases=[r for r in ledger if start<=r['return_year']<=end]
  for rule in ['always_hold','rates_expanding','rates_rolling20','ep_median20','ep_minus_bond']:
   eq=np.array([r['equity_return'] for r in cases]);alloc=np.array([r['signals'][rule] for r in cases]);rr=np.where(alloc,eq,0);cash=np.array([r['bill_return'] for r in cases]);withcash=np.where(alloc,eq,cash)
   gap=(rr-eq)*100;wealth=10000*float(np.prod(1+rr));n=len(cases)
   summaries.append({'period':name,'start':start,'end':end,'rule':rule,'years':n,'invested_years':int(alloc.sum()),'better':int((gap>.01).sum()),'same':int((abs(gap)<=.01).sum()),'worse':int((gap<-.01).sum()),'ending_value':wealth,'cagr_pct':((wealth/10000)**(1/n)-1)*100,'mean_year_pct':float(rr.mean()*100),'median_year_pct':float(np.median(rr)*100),'mean_gap_pp':float(gap.mean()),'ending_value_bill_cash':10000*float(np.prod(1+withcash))})
 diagnostics=[]
 for h in [1,3,5]:
  cases=[r for r in ledger if str(h) in r['forward_returns']];x=np.array([r['residual_pp'] for r in cases]);y=np.array([r['forward_returns'][str(h)] for r in cases]);pos=y[x>0];neg=y[x<=0]
  diagnostics.append({'horizon_years':h,'observations':len(cases),'positive_residual_count':len(pos),'nonpositive_residual_count':len(neg),'correlation':float(np.corrcoef(x,y)[0,1]),'positive_residual_mean_return_pct':float(pos.mean()*100),'nonpositive_residual_mean_return_pct':float(neg.mean()*100)})
 audit_rows=[r for r in rows if r['year']<=2024];ax=np.array([[1,r['bond'],r['bond']-r['bill']] for r in audit_rows]);ay=np.array([r['ep'] for r in audit_rows]);ab=np.linalg.lstsq(ax,ay,rcond=None)[0];r2=1-float(np.square(ay-ax@ab).sum()/np.square(ay-ay.mean()).sum())
 audit={'period':'1960–2024','current_coefficients':[float(x) for x in ab],'current_r_squared_pct':r2*100,'slide_coefficients':[.0341,.5618,-.1161],'slide_r_squared_pct':47.4,'matches_slide':False,'note':'The current workbook does not reproduce the screenshot regression. Source vintage/definition differences are unresolved. These results test the stated idea on the downloaded data, not an exact replication of the slide.'}
 d={'schema_version':1,'study_id':'valuation_rates_v1','as_of':'2026-12-01','research_only':True,'eligible_to_implement':False,'protocol':PROTOCOL,'source_audit':audit,'sources':[{'url':'https://pages.stern.nyu.edu/~adamodar/pc/datasets/'+f,'sha256':hashlib.sha256((OUT/f).read_bytes()).hexdigest()} for f in ['histimpl.xls','histretSP.xls']],'source_note':'The earnings workbook footnote says estimates were preserved as known at year-end; its cover date is stale despite rows through 2025. No independent vintage verification.','summaries':summaries,'diagnostics':diagnostics,'ledger':ledger}
 legacy_path=OUT/'petime.xls'
 if legacy_path.exists():
  f=pd.read_excel(legacy_path,sheet_name='Raw Data');f=f[pd.to_numeric(f.Year,errors='coerce').between(1960,2011)]
  lx=np.c_[np.ones(len(f)),f['T.Bond Rate'].astype(float),f['Bond-Bill'].astype(float)];ly=f['Earnings Yield'].astype(float).to_numpy();lb=np.linalg.lstsq(lx,ly,rcond=None)[0];lr2=1-float(np.square(ly-lx@lb).sum()/np.square(ly-ly.mean()).sum())
  assert len(f)==52 and np.allclose(lb,[.0316,.5987,-.2132],atol=.00005) and abs(lr2-.409226)<.000001
  d['source_followup']={'slide_url':'https://pages.stern.nyu.edu/~adamodar/pdfiles/invphilslides25/session33.pdf','workbook_url':'https://pages.stern.nyu.edu/~adamodar/pc/datasets/petime.xls','workbook_sha256':hashlib.sha256(legacy_path.read_bytes()).hexdigest(),'legacy_period':'1960–2011','legacy_observations':52,'legacy_coefficients':lb.tolist(),'legacy_r_squared_pct':lr2*100,'legacy_reproduced':True,'note':'The official 2025 slide deck confirms the screenshot coefficients. The book-linked PE workbook contains data only through 2012; its saved 52-observation regression ends in 2011 and reproduces correctly. The exact 1960–2024 input vintage behind the newer slide is still unavailable in these linked sources. This verifies our regression method, not an exact newer-slide replication.'}
 (OUT/'valuation-study.json').write_text(json.dumps(d,indent=2,allow_nan=False)+'\n')
 pd.DataFrame(summaries).to_csv(OUT/'summary.csv',index=False)
 dest=Path(__file__).resolve().parents[2]/'research_artifacts';raw=gzip.compress(json.dumps(d,allow_nan=False).encode(),mtime=0)
 (dest/'valuation-v1.json.gz').write_bytes(raw);(dest/'valuation-v1.manifest.json').write_text(json.dumps({'sha256':hashlib.sha256(raw).hexdigest()},indent=2)+'\n')
 print(pd.DataFrame(summaries[:5]).to_string(index=False));print(diagnostics)
if __name__=='__main__':main()
