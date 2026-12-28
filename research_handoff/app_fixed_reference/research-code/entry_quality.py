"""Source-call directional usefulness, same-stock/year base rates and exact cash dividends."""
import sys,json,gzip
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor,as_completed
import numpy as np,pandas as pd
R=Path(__file__).resolve().parents[2];W=R/'work';O=R/'outputs/app-historical-fidelity';D=W/'extended-rule-replay-2000-2026';sys.path.insert(0,str(W/'trading-desk'))
import validation_backtest as adapter
def run(t):
 meta=json.loads((O/'stocks-app50'/f'{t}.json').read_text())
 if meta['status']!='included':return t
 raw=adapter.load_provider(D/'provider'/f'{t}.csv');nom,_=adapter.prepare_frame(raw);rows=[]
 with gzip.open(O/'tapes-app50'/f'{t}.jsonl.gz','rt') as f:
  for line in f:
   r=json.loads(line)
   if r['session']<'2021-01-04':continue
   rows.append({'session':r['session'],'action':r['receipt']['action'],'entry_size':r['state'].get('entry_size')})
 a=pd.DataFrame(rows);a.index=pd.to_datetime(a.session);a['year']=a.index.year;div=raw.Dividends.cumsum();mark=raw.Close+div;summaries=[];events=[];checks=0
 for h in [21,63,252]:
  op=raw.Open.shift(-1);gain=(raw.Close.shift(-h)+div.shift(-h)-div.shift(-1))/op-1
  low=mark.shift(-1).iloc[::-1].rolling(h,min_periods=h).min().iloc[::-1];worst=((low-div.shift(-1))/op-1).clip(upper=0)
  z=a.copy();z['return_pct']=(gain*100).reindex(z.index);z['worst_close_excursion_pct']=(worst*100).reindex(z.index);z=z.dropna(subset=['return_pct','worst_close_excursion_pct']);z['positive']=z.return_pct>0;z['horizon']=h;z['ticker']=t
  z['entry_open']=raw.Open.shift(-1).reindex(z.index);z['end_session']=[str(raw.index[raw.index.get_loc(d)+h].date()) for d in z.index]
  if not len(z):events.append(z.reset_index(drop=True));continue
  base=z.groupby('year').agg(base_mean_return_pct=('return_pct','mean'),base_positive_pct=('positive',lambda s:s.mean()*100),base_dates=('session','size'))
  g=z.groupby(['year','action']).agg(observations=('session','size'),mean_return_pct=('return_pct','mean'),median_return_pct=('return_pct','median'),positive_pct=('positive',lambda s:s.mean()*100),mean_worst_close_excursion_pct=('worst_close_excursion_pct','mean')).reset_index().merge(base,on='year');g['excess_over_stock_year_base_pp']=g.mean_return_pct-g.base_mean_return_pct;g['positive_frequency_lift_pp']=g.positive_pct-g.base_positive_pct;g['ticker']=t;g['horizon']=h;summaries+=g.to_dict('records');events.append(z.reset_index(drop=True))
  for pos in sorted(set([0,len(z)//2,len(z)-1])) if len(z) else []:
   row=z.iloc[pos];start=raw.index.get_loc(pd.Timestamp(row.session))+1;end=start+h;v=nom.iloc[start:end];q=100000/float(v.Open.iloc[0]);cash=0.
   for j,(_,b) in enumerate(v.iterrows()):
    if j:q*=float(b['Stock Splits']) or 1.;cash+=q*float(b.Dividends)
   actual=(cash+q*float(v.Close.iloc[-1]))/1000-100;assert abs(actual-row.return_pct)<2e-6,(t,h,row.session,actual,row.return_pct);checks+=1
 pd.concat(events,ignore_index=True).to_csv(O/'entry-outcomes'/f'{t}.csv.gz',index=False,compression={'method':'gzip','mtime':0});(O/'entry-outcome-summaries'/f'{t}.json').write_text(json.dumps({'ticker':t,'rows':summaries,'independent_wallet_checks':checks},separators=(',',':')))
 return t
def main():
 for d in ['entry-outcomes','entry-outcome-summaries']:(O/d).mkdir(exist_ok=True)
 names=sorted(p.stem for p in (O/'stocks-app50').glob('*.json'));assert len(names)==504
 if '--missing-only' in sys.argv:names=[t for t in names if not (O/'entry-outcome-summaries'/f'{t}.json').exists()]
 with ProcessPoolExecutor(max_workers=2) as p:
  for i,f in enumerate(as_completed([p.submit(run,t) for t in names]),1):print(i,len(names),f.result(),flush=True)
if __name__=='__main__':main()
