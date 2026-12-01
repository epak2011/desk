"""Frozen five-strategy ETF adaptations; no parameter search or paid calls."""
from pathlib import Path
import json,gzip,hashlib
import numpy as np
import pandas as pd
HERE=Path(__file__).resolve().parent
OUT=Path('outputs/published-strategy-suite')
GLOBAL=['SPY','EFA','IEF','VNQ','DBC']
SECTORS=sorted(['XLB','XLE','XLF','XLI','XLK','XLP','XLU','XLV','XLY'])
REQUIRED={'faber':GLOBAL,'dual':['SPY','EFA','AGG'],'sector':SECTORS,'volatility':['SPY'],'risk_parity':GLOBAL,'equal5':GLOBAL,'equal_equity':['SPY','EFA'],'equal_sector':SECTORS,'SPY':['SPY'],'QQQ':['QQQ']}
CONTROLS={'faber':'equal5','dual':'equal_equity','sector':'equal_sector','volatility':'SPY','risk_parity':'equal5'}
NAMES={'SPY':'SPY buy and hold','QQQ':'QQQ buy and hold','equal5':'Equal-weight five assets','equal_equity':'50% SPY / 50% EFA','equal_sector':'Equal-weight nine sectors'}

def equal_risk(cov):
 # Convex risk-budgeting objective: .5*x'C*x - sum(log(x))/n.
 n=len(cov);x=1/np.sqrt(np.diag(cov));b=1/n
 for iteration in range(10000):
  old=x.copy()
  for i in range(n):
   a=cov[i,i];c=float(cov[i]@x-a*x[i]);x[i]=(-c+np.sqrt(c*c+4*a*b))/(2*a)
  if np.max(np.abs(x-old)/np.maximum(x,1e-12))<1e-12:break
 w=x/x.sum();rc=w*(cov@w);rc/=rc.sum()
 assert np.max(np.abs(rc-1/n))<1e-7,'ERC solver did not converge'
 return w

def allocation(rule,history):
 """Only a truncated history is accepted; execution/forward prices are absent."""
 req=REQUIRED[rule];h=history[req];last=h.index[-1]
 assert h.iloc[-1].notna().all(),(rule,last)
 if rule in ['SPY','QQQ']:return {rule:1.0}
 if rule in ['equal5','equal_equity','equal_sector']:return {t:1/len(req) for t in req}
 monthly=h.groupby(h.index.to_period('M')).tail(1)
 if rule=='faber':
  x=monthly.tail(10);assert len(x)==10 and x.notna().all().all()
  return {t:.2 if x[t].iloc[-1]>x[t].mean() else 0.0 for t in req}
 if rule=='dual':
  assert len(monthly)>=13
  m=monthly[['SPY','EFA']].iloc[-1]/monthly[['SPY','EFA']].iloc[-13]-1
  assert m.notna().all()
  winner=sorted(m.index,key=lambda t:(-m[t],t))[0] if m['SPY']>0 else 'AGG'
  return {winner:1.0}
 if rule=='sector':
  assert len(monthly)>=7
  m=monthly.iloc[-1]/monthly.iloc[-7]-1;assert m.notna().all()
  return {t:1/3 for t in sorted(req,key=lambda t:(-m[t],t))[:3]}
 returns=h.pct_change(fill_method=None)
 if rule=='volatility':
  x=returns.loc[returns.index.to_period('M')==last.to_period('M'),'SPY'].dropna();assert len(x)>=15
  return {'SPY':float(min(1,.1**2/252/max(float(x.var(ddof=1)),1e-12)))}
 x=returns.tail(126);assert len(x)==126 and x.notna().all().all()
 cov=x.cov().to_numpy();cov=.9*cov+.1*np.diag(np.diag(cov))
 return dict(zip(req,map(float,equal_risk(cov))))

def replay(rule,opens,closes,start,end,cache):
 dates=closes.loc[start:end].index;symbols=list(closes.columns);units=np.zeros(len(symbols));cash=10000.;path=[];ledger=[];opening=[];turnover=[]
 for day in dates:
  op=opens.loc[day].to_numpy();cp=closes.loc[day].to_numpy();held=units!=0
  assert np.isfinite(op[held]).all() and np.isfinite(cp[held]).all()
  equity=cash+float(units[held]@op[held]);opening.append(equity)
  idx=closes.index.get_loc(day)
  first=day==dates[0] or closes.index[idx-1].month!=day.month
  if first:
   signal=closes.index[idx-1];key=(rule,str(signal.date()))
   if key not in cache:cache[key]=allocation(rule,closes.loc[:signal])
   weights=cache[key];assert min(weights.values())>=0 and sum(weights.values())<=1+1e-8
   target=np.array([weights.get(t,0) for t in symbols]);active=target>0;assert np.isfinite(op[active]).all()
   newunits=np.zeros(len(symbols));newunits[active]=equity*target[active]/op[active]
   traded=float(np.nansum(np.abs(newunits-units)*op))/equity
   turnover.append(traded)
   units=newunits;cash=equity*(1-sum(weights.values()))
   ledger.append({'signal':str(signal.date()),'execution':str(day.date()),'weights':weights,'cash_weight':max(0.,1-sum(weights.values())),'traded_fraction':traded})
  held=units!=0;value=cash+float(units[held]@cp[held]);assert value>0 and np.isfinite(value)
  path.append(value)
 return {'dates':dates,'values':np.array(path),'opening':np.array(opening),'ledger':ledger,'turnover':turnover}

def stats(r):
 values=r['values'];dates=r['dates'];prior=10000.;annual=[]
 for y in sorted(set(dates.year)):
  last=values[np.flatnonzero(dates.year==y)[-1]];annual.append({'year':int(y),'return_pct':float((last/prior-1)*100)});prior=last
 elapsed=(dates[-1]-dates[0]).days/365.25
 peak=np.maximum.accumulate(np.r_[10000,values]);draw=np.r_[10000,values]/peak-1
 daily=np.r_[10000,values][1:]/np.r_[10000,values][:-1]-1;sample=pd.Series(values,index=dates).groupby(dates.to_period('M')).tail(1)
 points=[{'date':str(dates[0].date()),'value':float(values[0])}]+[{'date':str(day.date()),'value':float(v)} for day,v in sample.items() if day!=dates[0]]
 return {'start':str(dates[0].date()),'end':str(dates[-1].date()),'final_value':float(values[-1]),'total_return_pct':float((values[-1]/10000-1)*100),'cagr_pct':float(((values[-1]/10000)**(1/elapsed)-1)*100),'mean_year_pct':float(np.mean([a['return_pct'] for a in annual])),'median_year_pct':float(np.median([a['return_pct'] for a in annual])),'max_drawdown_pct':float(draw.min()*100),'daily_volatility_pct':float(daily.std(ddof=1)*np.sqrt(252)*100),'annual':annual,'points':points,'annual_traded_pct':float(sum(r['turnover'][1:])/elapsed*100),'rebalance_count':len(r['ledger']),'ledger':r['ledger']}

def compare_years(a,b):
 gaps=[x['return_pct']-y['return_pct'] for x,y in zip(a['annual'],b['annual'])];assert [x['year'] for x in a['annual']]==[x['year'] for x in b['annual']]
 return {'better':sum(g>.01 for g in gaps),'same':sum(abs(g)<=.01 for g in gaps),'worse':sum(g<-.01 for g in gaps),'denominator':len(gaps),'mean_gap_pp':float(np.mean(gaps))}

def rolling(a,b,years):
 dates=a['dates'];rows=[];starts=pd.Series(dates,index=dates).groupby(dates.to_period('M')).head(1)
 for day in starts:
  start=dates.get_loc(day);end=dates.searchsorted(day+pd.DateOffset(years=years))
  if end>=len(dates):continue
  av=float(a['values'][end]/a['opening'][start]-1);bv=float(b['values'][end]/b['opening'][start]-1)
  rows.append({'start':str(day.date()),'end':str(dates[end].date()),'strategy_return_pct':av*100,'benchmark_return_pct':bv*100,'gap_pp':(av-bv)*100})
 gaps=[r['gap_pp'] for r in rows]
 return {'horizon':years,'cohorts':len(rows),'better':sum(g>.01 for g in gaps),'same':sum(abs(g)<=.01 for g in gaps),'worse':sum(g<-.01 for g in gaps),'median_gap_pp':float(np.median(gaps)) if gaps else None,'ledger':rows}

def main():
 protocol=json.loads((HERE/'protocol.json').read_text());OUT.mkdir(parents=True,exist_ok=True)
 frozen=OUT/'protocol.json'
 if frozen.exists():assert json.loads(frozen.read_text())==protocol,'Protocol changed after freeze'
 else:frozen.write_text(json.dumps(protocol,indent=2)+'\n')
 price={};opening={};manifest=[]
 for path in sorted((OUT/'provider').glob('*.csv')):
  f=pd.read_csv(path,index_col='Date',parse_dates=True);assert f.index.is_unique and f.index.is_monotonic_increasing
  t=path.stem;price[t]=f['Adj Close'];opening[t]=f.Open*f['Adj Close']/f.Close
  manifest.append({'ticker':t,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'start':str(f.index[0].date()),'end':str(f.index[-1].date()),'rows':len(f)})
 closes=pd.DataFrame(price);opens=pd.DataFrame(opening).reindex(closes.index);assert len(manifest)==16
 strategies=[s['id'] for s in protocol['strategies']];cache={};windows=[]
 for name,start,end in [('common','2008-01-01','2025-12-31'),('early','2008-01-01','2017-12-31'),('later','2018-01-01','2025-12-31')]:
  rules=strategies+list(NAMES);runs={rule:replay(rule,opens,closes,start,end,cache) for rule in rules};summaries={rule:stats(r) for rule,r in runs.items()}
  for rule in strategies:
   summaries[rule]['comparisons']={control:compare_years(summaries[rule],summaries[control]) for control in ['SPY','QQQ',CONTROLS[rule]]}
   summaries[rule]['rolling']={control:[rolling(runs[rule],runs[control],h) for h in [1,3,5]] for control in ['SPY','QQQ',CONTROLS[rule]]}
  windows.append({'id':name,'start':start,'end':end,'results':[{'id':rule,**summaries[rule]} for rule in rules]})
 extended=[]
 for rule,start in [('sector','2000-01-01'),('dual','2004-01-01'),('volatility','2000-01-01')]:
  rules=list(dict.fromkeys([rule,'SPY','QQQ',CONTROLS[rule]]));runs={r:replay(r,opens,closes,start,'2025-12-31',cache) for r in rules};s={r:stats(v) for r,v in runs.items()}
  s[rule]['comparisons']={c:compare_years(s[rule],s[c]) for c in rules if c!=rule}
  extended.append({'strategy':rule,'start':start,'results':[{'id':r,**s[r]} for r in rules]})
 d={'schema_version':1,'study_id':protocol['study_id'],'as_of':'2026-12-01','research_only':True,'eligible_to_implement':False,'protocol':protocol,'input_manifest':manifest,'controls':NAMES,'windows':windows,'extended':extended}
 raw=json.dumps(d,separators=(',',':'),allow_nan=False).encode();(OUT/'suite.json').write_bytes(raw)
 dest=HERE.parents[1]/'research_artifacts';compressed=gzip.compress(raw,mtime=0);(dest/'published-suite-v1.json.gz').write_bytes(compressed);(dest/'published-suite-v1.manifest.json').write_text(json.dumps({'sha256':hashlib.sha256(compressed).hexdigest()},indent=2)+'\n')
 pd.DataFrame([{'window':w['id'],**{k:v for k,v in r.items() if k not in ['annual','points','ledger','comparisons','rolling']}} for w in windows for r in w['results']]).to_csv(OUT/'summary.csv',index=False)
 print(pd.read_csv(OUT/'summary.csv').query("window=='common'").to_string(index=False),flush=True)
if __name__=='__main__':main()
