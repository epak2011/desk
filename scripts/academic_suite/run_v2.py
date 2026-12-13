"""Reproduce fixed academic long-only portfolio comparisons from primary source files."""
import csv,gzip,hashlib,io,json,re,zipfile
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[5];SRC=ROOT/'outputs/academic-stock-research/sources';OUT=Path(__file__).resolve().parents[2]/'research_artifacts'
p=json.loads(Path(__file__).with_name('protocol_v2.json').read_text())
for source in json.loads((SRC/'download-manifest.json').read_text()):
 assert hashlib.sha256((SRC/source['file']).read_bytes()).hexdigest()==source['sha256'],source['file']
def french(file):
 z=zipfile.ZipFile(SRC/file);lines=z.read(z.namelist()[0]).decode('utf-8-sig').splitlines();blocks=[]
 for i,line in enumerate(lines):
  if re.match(r'^\s*\d{6},',line) and (i==0 or not re.match(r'^\s*\d{6},',lines[i-1])):
   end=i
   while end<len(lines) and re.match(r'^\s*\d{6},',lines[end]):end+=1
   d=pd.read_csv(io.StringIO('\n'.join([lines[i-1]]+lines[i:end])),index_col=0);d.columns=d.columns.str.strip();d.index=pd.PeriodIndex(d.index.astype(str),freq='M');d=d.mask(d.isin([-99.99,-999]));blocks.append(d/100)
 return blocks[0]
f=french('F-F_Research_Data_Factors_CSV.zip');series={'market':f['Mkt-RF']+f.RF};audits=[]
for s in p['strategies']:
 if s['id']=='quality':
  a=pd.read_excel(SRC/'Quality-Minus-Junk-10-QualitySorted-Portfolios-Monthly.xlsx',header=None);a=a.iloc[19:,[0,10]].dropna();idx=pd.to_datetime(a.iloc[:,0],errors='coerce');a=a.loc[idx.notna()];r=pd.Series(a.iloc[:,1].astype(float).values,index=pd.PeriodIndex(idx[idx.notna()],freq='M'));rf=pd.read_excel(SRC/'Quality-Minus-Junk-Factors-Monthly.xlsx',sheet_name='RF',header=18).dropna();rf.index=pd.PeriodIndex(pd.to_datetime(rf.iloc[:,0]),freq='M');r=r+rf.iloc[:,1].astype(float).reindex(r.index)
 else:r=french(s['file'])[s['column']]
 series[s['id']]=r.loc[:'2025-12'].dropna()
for ticker in ['SPY','QQQ']:
 raw=pd.read_csv(ROOT/f'outputs/published-strategy-suite/provider/{ticker}.csv',parse_dates=['Date']).set_index('Date')['Adj Close'].resample('ME').last().pct_change().dropna();raw.index=raw.index.to_period('M');series[ticker]=raw

def metrics(r):
 assert r.index.is_unique and len(r)==len(pd.period_range(r.index[0],r.index[-1],freq='M')) and (r>-1).all()
 wealth=np.r_[1.,np.cumprod(1+r.values)];annual=(1+r).groupby(r.index.year).prod()-1
 return {'start':str(r.index[0]),'end':str(r.index[-1]),'months':len(r),'final_value':float(wealth[-1]*10000),'cagr_pct':float((wealth[-1]**(12/len(r))-1)*100),'mean_year_pct':float(annual.mean()*100),'median_year_pct':float(annual.median()*100),'max_drawdown_pct':float(np.min(wealth/np.maximum.accumulate(wealth)-1)*100),'annual':[{'year':int(y),'return_pct':float(v*100)} for y,v in annual.items()],'points':[{'date':str(r.index[0]-1),'value':10000.}]+[{'date':str(t),'value':float(v*10000)} for t,v in zip(r.index,wealth[1:])],'monthly':[{'date':str(t),'return':float(v)} for t,v in r.items()]}
windows=[]
for wid,start,end in p['windows']:
 dates=pd.period_range(f'{start}-01',f'{end}-12',freq='M');rr={k:v.reindex(dates) for k,v in series.items() if not v.reindex(dates).isna().any()};results=[]
 for k,r in rr.items():
  m={'id':k,**metrics(r),'comparisons':{}}
  for b in ['market','SPY','QQQ']:
   if b not in rr or b==k:continue
   ar=(1+r).groupby(r.index.year).prod();br=(1+rr[b]).groupby(r.index.year).prod();gap=(ar-br)*100
   rolling=[]
   for h in [1,3,5,10]:
    n=h*12;g=((1+r).rolling(n).apply(np.prod,raw=True)-(1+rr[b]).rolling(n).apply(np.prod,raw=True)).dropna()*100
    rolling.append({'years':h,'cohorts':len(g),'better':int((g>.01).sum()),'same':int((abs(g)<=.01).sum()),'worse':int((g<-.01).sum()),'median_gap_pp':float(g.median()) if len(g) else None})
   m['comparisons'][b]={'years':len(gap),'better':int((gap>.01).sum()),'same':int((abs(gap)<=.01).sum()),'worse':int((gap<-.01).sum()),'rolling':rolling}
  results.append(m)
 windows.append({'id':wid,'name':f'{start}–{end}','results':results})
# Independent annual compounding route: compare scalar month-by-month wealth with vector results.
for w in windows:
 for r in w['results']:
  balance=10000.
  for row in r['monthly']:balance*=1+row['return']
  assert abs(balance-r['final_value'])<max(1e-6,1e-12*balance)
  for c in r['comparisons'].values():
   assert c['better']+c['same']+c['worse']==c['years']
   for g in c['rolling']:assert g['better']+g['same']+g['worse']==g['cohorts']
# Cross-check French annual source tables against compounded monthly input.
annual_checks=[]
for spec in p['strategies']:
 if 'file' not in spec:continue
 z=zipfile.ZipFile(SRC/spec['file']);lines=z.read(z.namelist()[0]).decode('utf-8-sig').splitlines()
 for i,line in enumerate(lines):
  if re.match(r'^\s*\d{4},',line):
   end=i
   while end<len(lines) and re.match(r'^\s*\d{4},',lines[end]):end+=1
   table=pd.read_csv(io.StringIO('\n'.join([lines[i-1]]+lines[i:end])),index_col=0);table.columns=table.columns.str.strip()
   calculated=(1+series[spec['id']]).groupby(series[spec['id']].index.year).prod().sub(1).mul(100)
   years=calculated.index.intersection(table.index);years=[y for y in years if len(series[spec['id']].loc[str(y)])==12]
   error=max(abs(calculated.loc[years]-table.loc[years,spec['column']]))
   assert error<.15,(spec['id'],error)
   annual_checks.append({'strategy':spec['id'],'years':len(years),'maximum_rounding_gap_pp':float(error)});break
d={'study_id':p['study_id'],'research_only':True,'eligible_to_implement':False,'protocol':p,'windows':windows,'source_manifest':json.loads((SRC/'download-manifest.json').read_text())+[{'file':f'{t}.csv','source':'Archived actual Yahoo adjusted-close history','sha256':hashlib.sha256((ROOT/f'outputs/published-strategy-suite/provider/{t}.csv').read_bytes()).hexdigest()} for t in ['SPY','QQQ']],'audit':{'annual_source_checks':annual_checks,'complete_months':True,'scalar_compounding':True,'denominators_reconcile':True,'quality_excess_to_total':True},'buffett':{'status':'Not reproduced','reason':'Buffett’s Alpha explains Berkshire returns using cheap, safe, quality exposures and financing. This study has neither Berkshire’s historical holdings nor its insurance financing; no synthetic Buffett strategy is presented.','url':'https://www.aqr.com/Insights/Research/Journal-Article/Buffetts-Alpha'}}
raw=gzip.compress(json.dumps(d,allow_nan=False,separators=(',',':')).encode(),mtime=0);OUT.mkdir(exist_ok=True);(OUT/'academic-stock-v2.json.gz').write_bytes(raw);(OUT/'academic-stock-v2.manifest.json').write_text(json.dumps({'sha256':hashlib.sha256(raw).hexdigest(),'study_id':p['study_id']},indent=2))
for w in windows:print(w['name'],[(r['id'],round(r['cagr_pct'],2)) for r in w['results']])
