"""Add separately dated YTD evidence; never overwrite completed-year study artifacts."""
from pathlib import Path
import ast,gzip,hashlib,io,json,os,re,runpy,zipfile
import numpy as np
import pandas as pd
HERE=Path(__file__).resolve().parent;BACK=HERE.parents[1];ROOT=BACK.parents[2];OUT=ROOT/'outputs/strategy-2026-coverage';DEST=BACK/'research_artifacts'

def french(file):
 z=zipfile.ZipFile(OUT/'sources'/file);lines=z.read(z.namelist()[0]).decode('utf-8-sig').splitlines()
 for i,line in enumerate(lines):
  if re.match(r'^\s*\d{6},',line):
   end=i
   while end<len(lines) and re.match(r'^\s*\d{6},',lines[end]):end+=1
   d=pd.read_csv(io.StringIO('\n'.join([lines[i-1]]+lines[i:end])),index_col=0);d.columns=d.columns.str.strip();d.index=pd.PeriodIndex(d.index.astype(str),freq='M');return d.mask(d.isin([-99.99,-999]))/100
 raise ValueError(file)

def row(id,name,path,baseline=10000):
 assert path.index.is_unique and path.index.is_monotonic_increasing and len(path)>1 and np.isfinite(path).all() and (path>0).all()
 values=path.to_numpy()/baseline*10000;wealth=np.r_[10000,values]
 sample=path.groupby(path.index.to_period('M')).tail(1)
 return dict(id=id,name=name,total_return_pct=float((values[-1]/10000-1)*100),final_value=float(values[-1]),max_drawdown_pct=float(100*np.min(wealth/np.maximum.accumulate(wealth)-1)),points=[dict(date=str(t.date()),value=float(v/baseline*10000)) for t,v in sample.items()])

def group(id,title,start,end,rows,basis,note,execution):
 assert set(['SPY','QQQ']).issubset(r['id'] for r in rows)
 for r in rows:
  for b in ['SPY','QQQ']:
   control=next(v for v in rows if v['id']==b);r['gap_'+b.lower()+'_pp']=r['total_return_pct']-control['total_return_pct']
 return dict(id=id,title=title,start=start,end=end,partial_year=True,completed_years=0,drawdown_basis=basis,note=note,execution=execution,results=rows)

def main():
 manifest=json.loads((OUT/'source-manifest.json').read_text())
 for m in manifest:
  if 'error' not in m:assert hashlib.sha256((OUT/m['file']).read_bytes()).hexdigest()==m['sha256']
 frames={p.stem:pd.read_csv(p,parse_dates=['Date']).set_index('Date') for p in (OUT/'provider').glob('*.csv')}
 cutoff=min(str(f.index[-1].date()) for f in frames.values());assert cutoff.startswith('2026-') and cutoff<='2026-12-11'
 groups=[]
 # Real ETF histories. YTD accounts start at the first January close, with no earlier exposure.
 rows=[]
 for t in ['SPY','QQQ','TQQQ','SPXL']:
  s=frames[t]['Adj Close'].loc['2026-01-01':cutoff];rows.append(row(t,t,s,s.iloc[0]))
 groups.append(group('funds','Index and leveraged funds','2026-01-02',cutoff,rows,'daily','Actual adjusted ETF prices include fund expenses and distributions. No added commissions or taxes. Daily leverage is not annual leverage.','One initial investment at the first January close; buy and hold.'))
 # Extend the interactive fund input cache using only the new dated source snapshot. v1 retained.
 px=pd.DataFrame({t:frames[t]['Adj Close'] for t in ['SPY','QQQ','SPXL','TQQQ']}).loc['2011-01-03':cutoff];assert px.notna().all().all() and (px>0).all().all()
 price=dict(tickers=list(px.columns),start=str(px.index[0].date()),end=cutoff,dates=[str(t.date()) for t in px.index],prices=px.to_numpy().tolist())
 write('etf-prices-v2',price,rows=len(px),source_manifest=manifest)
 # Monthly author portfolios use their latest COMPLETE supplied month, not December estimates.
 protocol=json.loads((BACK/'scripts/academic_suite/protocol_v2.json').read_text());series={}
 for spec in protocol['strategies']:
  if spec['id']=='quality':
   a=pd.read_excel(OUT/'sources/Quality-Minus-Junk-10-QualitySorted-Portfolios-Monthly.xlsx',header=None).iloc[19:,[0,10]].dropna();idx=pd.to_datetime(a.iloc[:,0],errors='coerce');a=a.loc[idx.notna()];r=pd.Series(a.iloc[:,1].astype(float).values,index=pd.PeriodIndex(idx[idx.notna()],freq='M'));rf=pd.read_excel(OUT/'sources/Quality-Minus-Junk-Factors-Monthly.xlsx',sheet_name='RF',header=18).dropna();rf.index=pd.PeriodIndex(pd.to_datetime(rf.iloc[:,0]),freq='M');r=r+rf.iloc[:,1].astype(float).reindex(r.index)
  else:r=french(spec['file'])[spec['column']]
  series[spec['id']]=r.dropna()
 end=min(s.index[-1] for s in series.values());assert str(end)>='2026-01' and str(end)<='2026-11'
 def monthly_path(r):
  v=r.loc['2026-01':str(end)];assert len(v)==end.month and v.notna().all();return pd.Series(10000*np.cumprod(1+v.to_numpy()),index=v.index.to_timestamp('M'))
 def monthly_controls():
  out=[]
  for t in ['SPY','QQQ']:
   s=frames[t]['Adj Close'];baseline=s.loc[:'2025-12-31'].iloc[-1];v=s.resample('ME').last().loc['2026-01-01':str(end.end_time.date())];out.append(row(t,t,v/baseline*10000))
  return out
 rows=[row(s['id'],s['name'],monthly_path(series[s['id']])) for s in protocol['strategies']]+monthly_controls()
 note='Author-maintained current-vintage portfolio histories; revised histories are not point-in-time holdings. No fees/taxes added. All strategy and benchmark observations end in the same completed month.'
 groups.append(group('academic','Published stock portfolios','2026-01-01',str(end.end_time.date()),rows,'month-end',note,'Published monthly portfolio returns compounded from December 2025 close; not executable holdings.'))
 m=series['momentum'];f=french('F-F_Research_Data_Factors_CSV.zip');market=f['Mkt-RF']+f.RF;signal=((1+m).rolling(12,min_periods=12).apply(np.prod,raw=True).shift(1)>1)
 variants={'momentum':m,'broader':.5*m+.5*french('10_Portfolios_Prior_12_2_CSV.zip')['PRIOR 9'],'quality_blend':.5*m+.5*series['quality'],'market_blend':.5*m+.5*market,'trend':m.where(signal,0)}
 names={'momentum':'Original momentum decile','broader':'Broader momentum blend','quality_blend':'Momentum + quality','market_blend':'Momentum + US market','trend':'Momentum with trend gate'}
 groups.append(group('variants','Fixed momentum variations','2026-01-01',str(end.end_time.date()),[row(k,names[k],monthly_path(v)) for k,v in variants.items()]+monthly_controls(),'month-end',note+' Trend exposure uses the preceding month’s signal.','Same fixed variants as the completed-year study; no new tuning.'))
 # Published ETF adaptations: reuse the unchanged allocation and next-open replay code.
 suite=runpy.run_path(str(BACK/'scripts/published_suite/run_suite.py'));closes=pd.DataFrame({t:f['Adj Close'] for t,f in frames.items()});opens=pd.DataFrame({t:f.Open*f['Adj Close']/f.Close for t,f in frames.items()});cache={};rows=[]
 specs=json.loads((BACK/'scripts/published_suite/protocol.json').read_text())['strategies']
 for sid,name in [(s['id'],s['name']) for s in specs]+[('SPY','SPY'),('QQQ','QQQ')]:
  result=suite['replay'](sid,opens,closes,'2026-01-01',cutoff,cache);rows.append(row(sid,name,pd.Series(result['values'],index=result['dates'])))
  (OUT/f'published-{sid}-ledger.json').write_text(json.dumps(result['ledger'],indent=2)+'\n')
 groups.append(group('published','Published strategy ETF adaptations','2026-01-02',cutoff,rows,'daily','Same frozen five ETF adaptations, not the original papers’ long/short implementations. Zero cash yield; fund expenses embedded. No parameter search.','Signals at prior month-end close; rebalance at next session open, including first January open.'))
 # Existing qualified January reconstruction. Keep the archive cutoff explicit and never forward-fill it.
 os.chdir(ROOT);adapter=ROOT/'work/january-allocation/replay_2026_adapter.py';tree=ast.parse(adapter.read_text())
 class NoAuditWrites(ast.NodeTransformer):
  def visit_Expr(self,node):
   if isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Attribute) and node.value.func.attr in ['to_csv','write_text']:return ast.copy_location(ast.Pass(),node)
   return self.generic_visit(node)
 ns={'__name__':'coverage_january','__file__':str(adapter)};exec(compile(ast.fix_missing_locations(NoAuditWrites().visit(tree)),str(adapter),'exec'),ns)
 data=ns['load_inputs']();events=json.loads((ROOT/'outputs/january-allocation/current-year-events.json').read_text());rows=[];selection=[]
 for n in [1,3,5]:
  picks,qual,ss,aa=ns['selections'](data,n,200);selection.extend(r for r in ss if r['year']==2026)
  result,path,journal,components=ns['replay'](data,2026,2026,n,200,'close',picks,qual,events,save_components=True)
  # Independent endpoint from original purchase lots and the documented WBD cash entitlement.
  first=data['cal'].searchsorted('2026-01-01');last=len(data['cal'])-1;endpoint=0.
  for t in picks[2026]:
   units=(10000/n)/data['a'][first,t]
   if data['names'][t]=='WBD':
    event=next(e for e in events if e['security']=='WBD');j=data['cal'].searchsorted(event['date']);endpoint+=units*data['a'][j-1,t]/data['cl'][j-1,t]*event['cash']
   else:endpoint+=units*data['a'][last,t]
  assert abs(endpoint-result['final_value'])<1e-7,(n,endpoint,result)
  path['date']=pd.to_datetime(path.date);rows.append(row(f'top{n}',f'January Top {n} (<200%)',path.set_index('date')['value']));path.to_csv(OUT/f'january-top{n}-ytd.csv',index=False)
  (OUT/f'january-top{n}-events.json').write_text(json.dumps(journal,indent=2)+'\n')
 archive_end=str(data['cal'][-1].date());start=int(data['cal'].searchsorted('2026-01-01'))
 for t in ['SPY','QQQ']:
  s=pd.Series(data['a'][start:,data['idx'][t]],index=data['cal'][start:]);rows.append(row(t,t,s,s.iloc[0]))
 groups.append(group('january','January stock momentum','2026-01-02',archive_end,rows,'daily','Conditional historical member/price reconstruction with explicit corporate-event treatment. Stock archive currently ends November 23; later ETF observations are not substituted into this comparison.','Rank at December 2025 close, prior-year total return strictly below 200%; equal-weight purchase at first January close, hold until next annual rebalance. Verified acquisition proceeds remain cash.'))
 (OUT/'january-selection.json').write_text(json.dumps(selection,indent=2)+'\n')
 extra=[adapter,ROOT/'outputs/january-allocation/current-year-events.json',ROOT/'outputs/historical-coverage-review/candidate/prices.parquet',ROOT/'outputs/historical-coverage-review/candidate/membership_intervals.parquet']
 manifest += [dict(file=str(p.relative_to(ROOT)),sha256=hashlib.sha256(p.read_bytes()).hexdigest(),source='Existing conditional archive and frozen January replay') for p in extra]
 result=dict(schema_version=1,study_id='strategy_2026_ytd_v1',as_of='2026-12-14',latest_fund_session=cutoff,research_only=True,eligible_to_implement=False,groups=groups,source_manifest=manifest,unavailable=[dict(id='pullback',reason='Completed 1/3/5-year purchase cohorts remain in the frozen study; incomplete 2026 cohorts cannot be counted as completed outcomes.'),dict(id='valuation',reason='The annual valuation regression has not been refreshed with qualified 2025 earnings and rate inputs; no 2026 allocation is inferred.'),dict(id='regime',reason='The frozen regime-selection study has no qualified 2026 replay.'),dict(id='policies',reason='The archived selection/holding study is frozen; January stock momentum and ETF YTD are separate replays.')])
 result['audit']={'january_lot_endpoints_match':True,'partial_year_excluded':True,'fixed_rules_no_parameter_search':True};write('strategy-2026-ytd-v1',result);(OUT/'summary.json').write_text(json.dumps(result,indent=2)+'\n');print([(g['id'],g['end'],[(r['id'],round(r['total_return_pct'],2)) for r in g['results']]) for g in groups])

def write(stem,data,**metadata):
 raw=gzip.compress(json.dumps(data,allow_nan=False,separators=(',',':')).encode(),mtime=0);(DEST/f'{stem}.json.gz').write_bytes(raw);(DEST/f'{stem}.manifest.json').write_text(json.dumps(dict(sha256=hashlib.sha256(raw).hexdigest(),**metadata),indent=2)+'\n')
if __name__=='__main__':main()
