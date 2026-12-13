"""Fixed momentum variations, dual benchmarks, and matched-date strategy shortlist."""
from pathlib import Path
import gzip,hashlib,json,math,runpy
import numpy as np
import pandas as pd
HERE=Path(__file__).resolve().parent;BACK=HERE.parents[1];ROOT=BACK.parents[2];OUT=BACK/'research_artifacts';protocol=json.loads((HERE/'protocol.json').read_text())
# The v2 author-history study is separate from (and preserves) published v1.
base=runpy.run_path(str(HERE.parent/'academic_suite/run_v2.py'));series=base['series'];metrics=base['metrics'];french=base['french']
momentum=series['momentum'];quality=series['quality'];market=series['market']
variants={'momentum':momentum,'broader':.5*momentum+.5*french('10_Portfolios_Prior_12_2_CSV.zip')['PRIOR 9'],'quality_blend':.5*momentum+.5*quality,'market_blend':.5*momentum+.5*market}
# Shift before using a return to govern this month's exposure.
signal=(1+momentum).rolling(12,min_periods=12).apply(np.prod,raw=True).shift(1)>1
variants['trend']=momentum.where(signal,0.)

def compare(r,b):
 annual=(1+r).groupby(r.index.year).prod()-1;ba=(1+b).groupby(b.index.year).prod()-1;g=(annual-ba)*100
 return {'years':len(g),'better':int((g>.01).sum()),'same':int((abs(g)<=.01).sum()),'worse':int((g<-.01).sum()),'mean_gap_pp':float(g.mean()),'median_gap_pp':float(g.median()),'annual_gap_pp':[{'year':int(y),'gap':float(v)} for y,v in g.items()]}
def report(data,start,end):
 dates=pd.period_range(f'{start}-01',f'{end}-12',freq='M');available={k:v.reindex(dates) for k,v in data.items() if not v.reindex(dates).isna().any()};rows=[]
 for k,r in available.items():
  item={'id':k,**metrics(r),'comparisons':{b:compare(r,available[b]) for b in ['SPY','QQQ'] if b in available and b!=k}}
  if all(b in available for b in ['SPY','QQQ']):
   a=(1+r).groupby(r.index.year).prod();wins=[(a-(1+available[b]).groupby(r.index.year).prod())>.0001 for b in ['SPY','QQQ']];item['both_wins']=int((wins[0]&wins[1]).sum())
  rows.append(item)
 return rows
windows=[]
for wid,start,end in protocol['windows']:
 rows=report({**variants,**{k:series[k] for k in ['SPY','QQQ']}},start,end)
 # Paired comparison of annual win indicators versus baseline. Not an independent-year guarantee.
 for b in ['SPY','QQQ']:
  if b not in [r['id'] for r in rows]:continue
  baseline=next(r for r in rows if r['id']=='momentum')['comparisons'][b]
  bw={v['year']:v['gap']>.01 for v in baseline['annual_gap_pp']}
  for r in rows:
   if r['id'] not in variants or r['id']=='momentum':continue
   c=r['comparisons'][b];cw={v['year']:v['gap']>.01 for v in c['annual_gap_pp']};gains=sum(cw[y] and not bw[y] for y in bw);losses=sum(bw[y] and not cw[y] for y in bw);n=gains+losses;p=min(1.,2*sum(math.comb(n,k) for k in range(min(gains,losses)+1))/2**n) if n else 1.
   c['versus_original']={'new_winning_years':gains,'lost_winning_years':losses,'net_wins':gains-losses,'paired_p_unadjusted':p}
 # Holm adjust eight variation/benchmark comparisons per displayed window.
 tests=sorted([(c['versus_original']['paired_p_unadjusted'],c['versus_original']) for r in rows for c in r['comparisons'].values() if 'versus_original' in c],key=lambda t:t[0]);previous=0
 for i,(p,c) in enumerate(tests):previous=max(previous,min(1.,p*(len(tests)-i)));c['paired_p_holm']=previous
 windows.append({'id':wid,'name':f'{start}–{end}','results':rows})

# Existing January portfolio retains its actual continuing-account history; normalize only the capital.
top=pd.read_csv(ROOT/'outputs/january-baskets-2000s/daily-top3-2000-2025-close.csv.gz',parse_dates=['date']).set_index('date')['value'];month=top.resample('ME').last().pct_change().dropna();month.index=month.index.to_period('M')
shortlist={'top3':month,'momentum':momentum}
daily={'top3':top}
for n in [1,5]:
 prices=pd.read_csv(ROOT/f'outputs/january-baskets-2000s/daily-top{n}-2000-2025-close.csv.gz',parse_dates=['date']).set_index('date')['value'];daily[f'top{n}']=prices;r=prices.resample('ME').last().pct_change().dropna();r.index=r.index.to_period('M');shortlist[f'top{n}']=r
for t in ['SPY','QQQ','TQQQ','SPXL']:
 folder='published-strategy-suite' if t in ['SPY','QQQ'] else 'etf-strategy-lab';path=ROOT/f'outputs/{folder}/provider/{t}.csv';prices=pd.read_csv(path,parse_dates=['Date']).set_index('Date')['Adj Close'];daily[t]=prices;r=prices.resample('ME').last().pct_change().dropna();r.index=r.index.to_period('M');shortlist[t]=r
head=[]
for wid,start,end in protocol['head_to_head_windows']:
 rows=report(shortlist,start,end)
 for r in rows:
  if r['id'] not in daily:continue
  raw=daily[r['id']];before=raw.loc[:f'{start-1}-12-31'];after=raw.loc[f'{start}-01-01':f'{end}-12-31'];assert len(before) and len(after)
  vals=np.r_[before.iloc[-1],after.values];r['daily_drawdown_pct']=float(np.min(vals/np.maximum.accumulate(vals)-1)*100)
  # Daily and monthly compounding must produce the same ending wealth.
  assert abs((after.iloc[-1]/before.iloc[-1])*10000-r['final_value'])<1e-6
 head.append({'id':wid,'name':f'{start}–{end}','results':rows})
# Reconcile Top 3 annual observations to the existing released January study.
saved=json.loads(gzip.decompress((OUT/'standalone-january-v1.json.gz').read_bytes()));released={a['year']:a['top3'] for a in saved['periods'][0]['annual_returns']}
for w in head:
 for row in w['results']:
  if row['id'] in ['top1','top3','top5']:
   truth={a['year']:a[row['id']] for a in saved['periods'][0]['annual_returns']}
   for a in row['annual']:assert abs(a['return_pct']-truth[a['year']])<1e-7
sources=[]
for path in [HERE/'protocol.json',OUT/'academic-stock-v2.json.gz',OUT/'standalone-january-v1.json.gz',*[ROOT/f'outputs/january-baskets-2000s/daily-top{n}-2000-2025-close.csv.gz' for n in [1,3,5]]]+[ROOT/f"outputs/{'published-strategy-suite' if t in ['SPY','QQQ'] else 'etf-strategy-lab'}/provider/{t}.csv" for t in ['SPY','QQQ','TQQQ','SPXL']]:sources.append({'file':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
# Keep a full, source-dated trend ledger; every decision's latest input month precedes exposure.
ledger=[{'month':str(t),'latest_signal_month':str(t-1),'momentum_weight':float(signal.loc[t]),'return':float(variants['trend'].loc[t])} for t in momentum.loc['1964-01':'2025-12'].index]
d={'study_id':protocol['study_id'],'research_only':True,'eligible_to_implement':False,'protocol':protocol,'windows':windows,'head_to_head':head,'names':{'top1':'January Top 1 (<200%)','top5':'January Top 5 (<200%)','top3':'January Top 3 (<200%)','momentum':'Original momentum decile','SPY':'SPY','QQQ':'QQQ','TQQQ':'TQQQ (3× daily Nasdaq-100)','SPXL':'SPXL (3× daily S&P 500)'},'trend_ledger':ledger,'source_manifest':sources,'control_expansion_note':'Previously tested January Top 1 and Top 5 added as reference controls after the initial Top 3 comparison; momentum variant rules unchanged.', 'statistics_note':'Paired exact binomial diagnostic for changes in annual win indicators; Holm correction over eight variation/benchmark comparisons within each window. Independence of years is an assumption; not proof of future performance. Both-benchmark wins are descriptive, not another selected statistical test.'}
raw=gzip.compress(json.dumps(d,allow_nan=False,separators=(',',':')).encode(),mtime=0);(OUT/'momentum-review-v1.json.gz').write_bytes(raw);(OUT/'momentum-review-v1.manifest.json').write_text(json.dumps({'sha256':hashlib.sha256(raw).hexdigest()},indent=2))
for w in windows+head:
 print('\n'+w['name'])
 for r in w['results']:print(r['id'],round(r['cagr_pct'],2),'SPY',r['comparisons'].get('SPY',{}).get('better'),'QQQ',r['comparisons'].get('QQQ',{}).get('better'),'both',r.get('both_wins'),'DD',round(r['max_drawdown_pct'],1))
