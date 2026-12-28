"""Independent pandas/vector arithmetic audit; does not call replay functions."""
from pathlib import Path
import pandas as pd,numpy as np,json,gzip,hashlib
R=Path(__file__).resolve().parent;A=R.parents[1]/'research_artifacts'
d=json.loads(gzip.decompress((A/'tqqq-timing-v1.json.gz').read_bytes()));frames={}
for t in ['SPY','QQQ','TQQQ']:
 f=pd.read_csv(R/'source'/f'{t}.csv',index_col='Date');f.index=pd.to_datetime(f.index.str[:10]);f['ao']=f['Open']*f['Adj Close']/f['Close'];f['dd']=f['Close']/f['Close'].rolling(252).max()-1;frames[t]=f
checked=0
for r in d['pullback_cohorts']:
 o,e=pd.Timestamp(r['origin']),pd.Timestamp(r['end']);source=frames[r['basis']]
 prev=source.index[source.index<o][-1];signals=source.loc[prev:e].iloc[:-1];hit=signals[signals['dd']<=-r['threshold']/100+1e-12]
 fill=None if hit.empty else source.index[source.index>hit.index[0]][0]
 assert (None if fill is None else str(fill.date()))==r['fill']
 if fill is None:wealth=10000.;dd=0.
 else:
  f=frames['TQQQ'];path=f.loc[fill:e,'Adj Close'].to_numpy()/f.loc[fill,'ao']*10000
  wealth=path[-1];p=np.concatenate(([10000.],path));dd=np.min(p/np.maximum.accumulate(p)-1)*100
 assert abs(wealth-r['account']['ending'])<1e-6 and abs(dd-r['account']['drawdown_pct'])<1e-9
 assert e<=o+pd.DateOffset(years=r['horizon'])<=pd.Timestamp(d['data_through'])
 for ticker,c in r['controls'].items():
  f=frames[ticker];expected=10000*f.loc[e,'Adj Close']/f.loc[o,'ao'];assert abs(expected-c['ending'])<1e-6
 checked+=1
for s in d['pullback_summaries']:
 rows=[r for r in d['pullback_cohorts'] if all(r[k]==s[k] for k in ['basis','threshold','horizon']) and (s['era']=='all' or r['era']==s['era'])]
 assert len(rows)==s['n']
 for ticker,c in s['comparisons'].items():
  gap=np.array([r['account']['ending']-r['controls'][ticker]['ending'] for r in rows]);assert c['better']==int((gap>.01).sum()) and c['same']==int((abs(gap)<=.01).sum()) and c['worse']==int((gap<-.01).sum())
 assert abs(np.median([r['account']['return_pct'] for r in rows])-s['median_return_pct'])<1e-9
for r in d['prior_year_cohorts']:
 t=r['basis'];f=pd.read_csv(R/'source'/('QQQ-warmup.csv' if t=='QQQ' and r['prior_year']==2010 else t+'.csv'));f.index=pd.to_datetime(f['Date'].str[:10]);y=r['prior_year'];last=f.loc[f.index.year==y,'Adj Close'].iloc[-1];prev=f.loc[f.index.year==y-1,'Adj Close'].iloc[-1];expected=100*(last/prev-1);assert abs(expected-r['prior_return_pct'])<1e-9
out=dict(passed=True,independent_engine='pandas rolling windows + vector wealth arithmetic',cohorts_checked=checked,prior_year_records_checked=len(d['prior_year_cohorts']),artifact_sha256=hashlib.sha256((A/'tqqq-timing-v1.json.gz').read_bytes()).hexdigest())
(R/'audit.json').write_text(json.dumps(out,indent=2));print(json.dumps(out))
