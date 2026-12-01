"""Prespecified waiting-to-buy experiment. No future highs or same-close fills."""
from pathlib import Path
import hashlib,json,statistics,gzip
import numpy as np
import pandas as pd

OUT=Path('outputs/index-pullback-study')
THRESHOLDS=list(range(5,51,5))
PROTOCOL={'frozen':'2026-12-01','primary_threshold_pct':10,'thresholds_pct':THRESHOLDS,'groups':{'Routine dip':[5,10],'Correction':[15,20],'Bear decline':[25,30,35],'Crash':[40,45,50]},'primary_lookback_sessions':252,'sensitivity_lookbacks':[63,'all_time'],'holding_years':[1,3,5],'cohorts':'first trading session of each month, April 2000 onward; completed horizons only','capital':10000,'baseline':'buy the same fund immediately at cohort-start open','signal':'closing price drawdown from trailing high, known before next-session open; historical split-adjusted Close, not adjusted total-return price','wait_policy':'first qualifying close, next-session open purchase; no forced deadline purchase; then hold until same common endpoint','zero_added_commissions_taxes':True,'primary_cash_yield_pct':0,'cash_sensitivity_pct':3,'limitations':['Overlapping cohorts are dependent; percentages are start-date cohorts, not stocks.','Retrospective price-history research, not an untouched holdout.','No best-threshold selection or live recommendation.','A 3% fixed cash-yield sensitivity is hypothetical, not historical Treasury returns.']}

def group(t):return next(k for k,v in PROTOCOL['groups'].items() if t in v)

def first_entry(drawdown,start,end,threshold):
    # Signal at start-1 is already known when cash arrives; end-close cannot fill within horizon.
    found=np.flatnonzero(drawdown[start-1:end]>=threshold/100-1e-12)
    return start+int(found[0]) if len(found) else None

def run():
 OUT.mkdir(parents=True,exist_ok=True)
 if (OUT/'protocol.json').exists():assert json.loads((OUT/'protocol.json').read_text())==PROTOCOL,'Protocol changed after freeze'
 else:(OUT/'protocol.json').write_text(json.dumps(PROTOCOL,indent=2))
 results=[];manifest=[];all_rows=[]
 for ticker in ['SPY','QQQ']:
    path=OUT/'provider'/f'{ticker}.csv';f=pd.read_csv(path,index_col='Date',parse_dates=True)
    assert f.index.is_unique and f.index.is_monotonic_increasing and (f[['Open','Close','Adj Close']]>0).all().all()
    dates=f.index;close=f['Close'].to_numpy();adj=f['Adj Close'].to_numpy();opens=(f.Open*f['Adj Close']/f.Close).to_numpy()
    manifest.append({'ticker':ticker,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'rows':len(f)})
    starts=f.loc['2000-04-01':].groupby(f.loc['2000-04-01':].index.to_period('M')).head(1).index
    for lookback in [252,63,'all_time']:
      high=np.maximum.accumulate(close) if lookback=='all_time' else f.Close.rolling(lookback,min_periods=lookback).max().to_numpy()
      drawdown=1-close/high
      for years in [1,3,5]:
        rows=[]
        for start_date in starts:
          start=int(dates.get_loc(start_date));end=int(dates.searchsorted(start_date+pd.DateOffset(years=years)))
          if end>=len(dates):continue
          assert start>252 and np.isfinite(drawdown[start-1])
          baseline=10000*adj[end]/opens[start]
          for threshold in THRESHOLDS:
            entry=first_entry(drawdown,start,end,threshold)
            value=10000 if entry is None else 10000*adj[end]/opens[entry]
            wait_days=int((dates[end if entry is None else entry]-start_date).days)
            yield_value=value*1.03**(wait_days/365.25)
            signal=None if entry is None else entry-1
            if entry is not None:
              assert start<=entry<=end and drawdown[signal]>=threshold/100-1e-12
              # Reconcile a direct share purchase against the total-return-unit ratio.
              shares=10000/f.Open.iloc[entry]
              independent=shares*f.Close.iloc[end]*(f['Adj Close'].iloc[end]/f.Close.iloc[end])/(f['Adj Close'].iloc[entry]/f.Close.iloc[entry])
              assert abs(independent-value)<1e-6
            row={'start':str(start_date.date()),'end':str(dates[end].date()),'threshold':threshold,'group':group(threshold),'entry':None if entry is None else str(dates[entry].date()),'signal':None if signal is None else str(dates[signal].date()),'signal_drawdown_pct':None if signal is None else float(drawdown[signal]*100),'wait_days':wait_days,'invested':entry is not None,'strategy_value':float(value),'immediate_value':float(baseline),'gap_pp':float((value-baseline)/100),'gap_3pct_cash_pp':float((yield_value-baseline)/100),'entry_price_vs_start_pct':None if entry is None else float((f.Open.iloc[entry]/f.Open.iloc[start]-1)*100)}
            rows.append(row);all_rows.append({'ticker':ticker,'lookback':lookback,'years':years,**row})
        for era in ['all','since_2011']:
          era_rows=[r for r in rows if era=='all' or r['start']>='2011-01-01']
          summary=[]
          for t in THRESHOLDS:
            sample=[r for r in era_rows if r['threshold']==t];gaps=[r['gap_pp'] for r in sample];entered=[r for r in sample if r['invested']]
            summary.append({'threshold':t,'group':group(t),'cohorts':len(sample),'better':sum(g>.01 for g in gaps),'same':sum(abs(g)<=.01 for g in gaps),'worse':sum(g<-.01 for g in gaps),'beat_pct':sum(g>.01 for g in gaps)/len(sample)*100,'invested_pct':len(entered)/len(sample)*100,'never_entered':len(sample)-len(entered),'median_gap_pp':statistics.median(gaps),'mean_gap_pp':statistics.mean(gaps),'median_wait_days':statistics.median(r['wait_days'] for r in sample),'median_wait_if_entered_days':statistics.median(r['wait_days'] for r in entered) if entered else None,'median_gap_3pct_cash_pp':statistics.median(r['gap_3pct_cash_pp'] for r in sample),'better_3pct_cash':sum(r['gap_3pct_cash_pp']>.01 for r in sample),'lower_entry_pct':sum(r['entry_price_vs_start_pct'] is not None and r['entry_price_vs_start_pct']<0 for r in sample)/len(sample)*100})
          results.append({'ticker':ticker,'lookback':str(lookback),'years':years,'era':era,'cohort_start':min(r['start'] for r in era_rows),'cohort_end':max(r['start'] for r in era_rows),'summary':summary,'cohorts':era_rows if lookback==252 else []})
 data={'schema_version':1,'study_id':'index_pullback_v1','as_of':'2026-12-01','research_only':True,'eligible_to_implement':False,'protocol':PROTOCOL,'input_manifest':manifest,'results':results}
 raw=json.dumps(data,separators=(',',':'),allow_nan=False);(OUT/'pullback-study.json').write_text(raw)
 dest=Path(__file__).resolve().parents[2]/'research_artifacts'
 compressed=gzip.compress(raw.encode(),mtime=0)
 (dest/'pullback-v1.json.gz').write_bytes(compressed)
 (dest/'pullback-v1.manifest.json').write_text(json.dumps({'sha256':hashlib.sha256(compressed).hexdigest()},indent=2)+'\n')
 (OUT/'manifest.json').write_text(json.dumps({'sha256':hashlib.sha256(raw.encode()).hexdigest(),'groups':len(results),'independent_purchase_reconciliations':sum(r['invested'] for r in all_rows),'unique_accounts':len(all_rows)},indent=2))
 pd.DataFrame(all_rows).to_csv(OUT/'cohort-ledger.csv.gz',index=False)
 pd.DataFrame([{'ticker':g['ticker'],'lookback':g['lookback'],'years':g['years'],'era':g['era'],**s} for g in results for s in g['summary']]).to_csv(OUT/'summary.csv',index=False)
 print('Saved',len(all_rows),'accounts;',len(results),'groups')
 print(pd.read_csv(OUT/'summary.csv').query("lookback == '252' and years == 3 and era == 'all'")[['ticker','threshold','beat_pct','median_gap_pp','invested_pct','median_wait_days']].to_string(index=False))

if __name__=='__main__':run()
