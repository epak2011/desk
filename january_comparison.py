"""Matched January-basket view. Summaries stay backend-owned; frozen inputs unchanged."""
import copy, csv, gzip, hashlib, io, json, math, statistics
from functools import lru_cache
from pathlib import Path
import momentum_research, strategy_coverage
from strategy_research import ResearchUnavailable
IDS=['top1','top3','top5','SPY','QQQ']
FRESH_IDS=['top1','top3','top5','SPY']
NAMES={'top1':'Top 1','top3':'Top 3','top5':'Top 5','SPY':'SPY','QQQ':'QQQ'}
EVIDENCE=Path(__file__).resolve().parent/'research_artifacts'/'january-fresh-evidence'
QQQ_WITHHOLD='QQQ is withheld from the fresh January-close comparison. The January study files do not contain a verified matching QQQ series, and the supplemental QQQ prices are a different study or vintage. Supplemental QQQ is not substituted for the missing January benchmark.'
CASH_NOTE='Cash and holdings are not independently reconciled. The saved evidence has account values, embedded SPY values, and named selections. It does not contain a purchase-quantity, fill-price, cash, or holdings ledger for these fresh starts.'
FRESH_WINDOWS_NOTE='Fresh January-close daily paths are included only for 2020–2025 and for the single years 2020 through 2025. Other completed-year windows keep the legacy December-close rebase and do not receive a fresh series.'

def _history(lo,hi):
 source=momentum_research.snapshot();long=next(w for w in source['head_to_head'] if w['id']=='stock_long')
 exact=next((w for w in source['head_to_head'] if w['name']==f'{lo}–{hi}'),None)
 rows=[]
 for id in IDS:
  r=next(r for r in long['results'] if r['id']==id);baseline=next(p['value'] for p in r['points'] if p['date']==f'{lo-1}-12')
  path=[{'date':p['date'],'value':10000*(p['value']/baseline)} for p in r['points'] if f'{lo-1}-12'<=p['date']<=f'{hi}-12']
  annual=[copy.deepcopy(a) for a in r['annual'] if lo<=a['year']<=hi]
  assert len(annual)==hi-lo+1 and len(path)==12*len(annual)+1
  balance=10000.
  for a in annual:balance*=1+a['return_pct']/100
  assert math.isclose(balance,path[-1]['value'],abs_tol=1e-5)
  peak=10000.;dd=0.
  for p in path:peak=max(peak,p['value']);dd=min(dd,p['value']/peak-1)
  same=next((v for v in exact['results'] if v['id']==id),None) if exact else None
  daily=same.get('daily_drawdown_pct') if same else None
  rows.append(dict(id=id,name=NAMES[id],final_value=path[-1]['value'],total_return_pct=100*(path[-1]['value']/10000-1),cagr_pct=100*((path[-1]['value']/10000)**(1/len(annual))-1),mean_year_pct=statistics.mean(a['return_pct'] for a in annual),median_year_pct=statistics.median(a['return_pct'] for a in annual),drawdown_pct=daily if daily is not None else dd*100,drawdown_basis='daily' if daily is not None else 'month-end',annual=annual,points=path))
 return rows,source['artifact_sha256'],dict(label=f'{lo}–{hi}',start=f'{lo}-01',end=f'{hi}-12',partial=False,complete_years=hi-lo+1,note='All five existing continuing-account histories are rebased to $10,000 at the preceding December close, through the selected December close. Baskets rebalance at the first January trading close. This preserves the original study, rather than silently substituting a fresh-cash first-January-close account.')

def _ytd():
 source=strategy_coverage.snapshot();g=next(g for g in source['groups'] if g['id']=='january');rows=[]
 for id in IDS:
  r=next(r for r in g['results'] if r['id']==id)
  rows.append(dict(id=id,name=NAMES[id],final_value=r['final_value'],total_return_pct=r['total_return_pct'],cagr_pct=None,mean_year_pct=None,median_year_pct=None,drawdown_pct=r['max_drawdown_pct'],drawdown_basis=g['drawdown_basis'],annual=[dict(year=2026,return_pct=r['total_return_pct'])],points=[dict(date=g['start'],value=10000)]+copy.deepcopy(r['points'])))
 return rows,source['artifact_sha256'],dict(label='2026 YTD',start=g['start'],end=g['end'],partial=True,complete_years=0,note=g['execution']+' '+g['note']+' Partial-year returns are not annualized or counted as completed years.')

def _fresh_supported(lo,hi):
 return (lo,hi)==(2020,2025) or (lo==hi and 2020<=lo<=2025)

def _curve_name(account,lo,hi):
 return f'daily-{account}-{lo}-{hi}-close.csv.gz'

@lru_cache(maxsize=1)
def _evidence_manifest():
 try:
  manifest=json.loads((EVIDENCE/'manifest.json').read_text())
  if manifest.get('source_commit')!='7ea7dc4b7c5feea4887f7f3d91eb2897b9f8bf88':raise ValueError('commit')
  files={}
  for item in manifest['files']:
   raw=(EVIDENCE/item['file']).read_bytes()
   if hashlib.sha256(raw).hexdigest()!=item['sha256']:raise ValueError('digest')
   files[(item['account'],item['window'])]=item
  return manifest,files
 except (OSError,ValueError,KeyError,TypeError,json.JSONDecodeError) as exc:
  raise ResearchUnavailable('The saved fresh January evidence is unavailable.') from exc

def _read_curve(account,lo,hi):
 manifest,files=_evidence_manifest();window=f'{lo}-{hi}';item=files[(account,window)]
 rows=list(csv.DictReader(io.StringIO(gzip.decompress((EVIDENCE/item['file']).read_bytes()).decode())))
 if not rows or not rows[0]['date'].startswith(f'{lo}-01-'):raise ValueError('start')
 dates=[r['date'] for r in rows]
 if dates!=sorted(dates) or len(dates)!=len(set(dates)):raise ValueError('dates')
 if not math.isclose(float(rows[0]['value']),10000,abs_tol=1e-6):raise ValueError('capital')
 if not rows[-1]['date'].startswith(f'{hi}-12-'):raise ValueError('end')
 return rows,item['sha256']

def _month_points(rows,column):
 points=[{'date':rows[0]['date'],'value':float(rows[0][column])}]
 last={}
 for r in rows:last[r['date'][:7]]=r
 for month in sorted(last):
  r=last[month]
  if r['date']!=points[0]['date']:points.append({'date':r['date'],'value':float(r[column])})
 return points

def _annual(rows,column,lo,hi):
 by_year={}
 for r in rows:by_year[int(r['date'][:4])]=float(r[column])
 annual=[];prior=float(rows[0][column])
 for year in range(lo,hi+1):
  end=by_year[year];annual.append({'year':year,'return_pct':100*(end/prior-1)});prior=end
 return annual

def _drawdown(rows,column):
 peak=float(rows[0][column]);dd=0.
 for r in rows:
  value=float(r[column]);peak=max(peak,value);dd=min(dd,value/peak-1)
 return dd*100

def _fresh_row(account,rows,column,lo,hi):
 annual=_annual(rows,column,lo,hi);points=_month_points(rows,column);final=float(rows[-1][column])
 balance=float(rows[0][column])
 for a in annual:balance*=1+a['return_pct']/100
 assert math.isclose(balance,final,rel_tol=0,abs_tol=1e-6)
 years=len(annual)
 return dict(id=account,name=NAMES[account],final_value=final,total_return_pct=100*(final/10000-1),cagr_pct=100*((final/10000)**(1/years)-1),mean_year_pct=statistics.mean(a['return_pct'] for a in annual),median_year_pct=statistics.median(a['return_pct'] for a in annual),drawdown_pct=_drawdown(rows,column),drawdown_basis='daily',annual=annual,points=points,start_date=rows[0]['date'],start_value=float(rows[0][column]))

def _require_aligned_curves(curves):
 dates=[r['date'] for r in curves['top1']]
 if not dates:raise ValueError('dates')
 spy_dates=None
 for account in ['top1','top3','top5']:
  rows=curves[account]
  account_dates=[r['date'] for r in rows]
  if account_dates!=dates:raise ValueError('date mismatch')
  if any('spy_value' not in r for r in rows):raise ValueError('embedded spy')
  # Embedded SPY has no separate date column. Its date array is the dates of the rows that carry spy_value.
  account_spy_dates=[r['date'] for r in rows if 'spy_value' in r]
  if account_spy_dates!=account_dates:raise ValueError('spy dates')
  if spy_dates is None:spy_dates=account_spy_dates
  elif account_spy_dates!=spy_dates:raise ValueError('spy dates')
  if account!='top1' and [r['spy_value'] for r in rows]!=[r['spy_value'] for r in curves['top1']]:raise ValueError('spy mismatch')
 if spy_dates!=dates:raise ValueError('spy dates')
 return dates

def _fresh(lo,hi,period):
 withheld=[dict(id='QQQ',reason=QQQ_WITHHOLD)]
 base=dict(interpretation='fresh_january_close_investment',label='Partial fresh January-close comparison. Top 1, Top 3, Top 5, and the January study embedded SPY only. This is not a complete five-account comparison.',complete_five_account_comparison=False,partial_comparison=True,cash_and_holdings_reconciled=False,cash_and_holdings_note=CASH_NOTE,withheld_accounts=withheld,qqq_withheld=True,supplemental_prices_used=False,benchmark='January study embedded spy_value')
 if period=='ytd':
  return {**base,'available':False,'reason':'2026 YTD stays a separate partial-year payload. It is not mixed into this completed-year fresh series.','results':[],'scope':None,'source_sha256':None}
 if not _fresh_supported(lo,hi):
  return {**base,'available':False,'reason':FRESH_WINDOWS_NOTE,'results':[],'scope':None,'source_sha256':None}
 try:
  curves={};hashes=[]
  for account in ['top1','top3','top5']:
   rows,digest=_read_curve(account,lo,hi);curves[account]=rows;hashes.append(digest)
  _require_aligned_curves(curves)
  spy_rows=curves['top1']
  if not math.isclose(float(spy_rows[0]['spy_value']),10000,abs_tol=1e-6):raise ValueError('spy capital')
  built=[_fresh_row(account,curves[account],'value',lo,hi) for account in ['top1','top3','top5']]
  built.append(_fresh_row('SPY',spy_rows,'spy_value',lo,hi))
  spy=next(r for r in built if r['id']=='SPY')
  for r in built:
   gaps=[a['return_pct']-c['return_pct'] for a,c in zip(r['annual'],spy['annual'])]
   r['comparisons']={'SPY':dict(final_gap=r['final_value']-spy['final_value'],better=sum(g>.01 for g in gaps),same=sum(abs(g)<=.01 for g in gaps),worse=sum(g<-.01 for g in gaps),years=len(gaps))}
   r['comparisons']['QQQ']=dict(withheld=True,reason=QQQ_WITHHOLD,final_gap=None,better=None,same=None,worse=None,years=0)
  digest=hashlib.sha256(''.join(hashes).encode()).hexdigest()
  scope=dict(label=f'{lo}–{hi}',start=spy_rows[0]['date'],end=spy_rows[-1]['date'],partial=False,complete_years=hi-lo+1,note='Fresh $10,000 at the first January trading close. Top 1, Top 3, Top 5, and SPY use the saved January-study curves, including the SPY values embedded on those curves. QQQ is withheld. Cash and holdings are not independently reconciled. This is not a complete five-account comparison.')
  return {**base,'available':True,'reason':None,'results':built,'scope':scope,'source_sha256':digest}
 except (ResearchUnavailable,AssertionError,KeyError,ValueError,TypeError,OSError,EOFError) as exc:
  raise ResearchUnavailable('The partial fresh January comparison cannot be reconciled.') from exc

def _legacy(rows,scope):
 return dict(interpretation='continuing_account_december_close_rebase',label='Legacy December-close rebase. Each account is marked to $10,000 at the preceding December close. This is not a fresh January purchase.',complete_five_account_comparison=True,results=copy.deepcopy(rows),scope=copy.deepcopy(scope))

@lru_cache(maxsize=512)
def _comparison(lo,hi,period):
 rows,digest,scope=_ytd() if period=='ytd' else _history(lo,hi)
 for r in rows:
  r['comparisons']={}
  for b in ['SPY','QQQ']:
   control=next(v for v in rows if v['id']==b)
   gaps=[a['return_pct']-c['return_pct'] for a,c in zip(r['annual'],control['annual'])] if not scope['partial'] else []
   r['comparisons'][b]=dict(final_gap=r['final_value']-control['final_value'],better=sum(g>.01 for g in gaps),same=sum(abs(g)<=.01 for g in gaps),worse=sum(g<-.01 for g in gaps),years=len(gaps))
 fresh=_fresh(lo,hi,period)
 limitations=['Historical membership, prices and corporate-action reconstruction remain conditional research inputs, not a globally vendor-certified investable universe.','These rules were developed through historical exploration. Historical outperformance is not a forecast.','Custom year ranges supply month-end drawdowns. Exact previously saved full windows also retain their daily drawdowns; the basis is explicitly labelled.','The fresh January-close series is partial. QQQ is withheld, and cash and holdings are not independently reconciled.','Supplemental SPY and QQQ prices are not used for the fresh series.']
 if period=='ytd':
  interpretation='partial_year_first_january_close'
  label='2026 YTD starts with $10,000 at the first January close. This partial year is not a December-close rebase and is not mixed into completed-year results.'
  legacy=None
 else:
  interpretation='continuing_account_december_close_rebase'
  label='Legacy December-close rebase. The results list is not a fresh January purchase and is not a complete fresh five-account comparison.'
  legacy=_legacy(rows,scope)
 return dict(study_id='january_winners_comparison_v1',research_only=True,eligible_to_implement=False,initial_capital=10000,available_start_year=2001,available_end_year=2025,source_sha256=digest,scope=scope,results=rows,results_interpretation=interpretation,results_label=label,complete_fresh_comparison=False,legacy=legacy,fresh=fresh,rules=['At the final December trading close, rank eligible historical S&P 500 stocks by the previous calendar year’s total return.','Exclude stocks whose prior-year return was 200% or more.','At the first January trading close, own the highest-ranked 1, 3 or 5 eligible stocks. Top 3 and Top 5 start equally weighted.','Hold until the next January rebalance. Documented acquisitions convert to cash or successor shares; cash waits until rebalance.','SPY and QQQ are buy-and-hold total-return benchmarks on the same period and starting capital. No added money, commissions or taxes.'],limitations=limitations)

def comparison(start_year=2001,end_year=2025,period='history'):
 if period not in ['history','ytd']:raise ValueError('Choose completed years or 2026 YTD.')
 if period=='history' and not 2001<=start_year<=end_year<=2025:raise ValueError('Choose start and end years from 2001 through 2025, with start no later than end.')
 try:return copy.deepcopy(_comparison(start_year,end_year,period))
 except ResearchUnavailable:raise
 except (AssertionError,KeyError,StopIteration,TypeError,ZeroDivisionError) as exc:raise ResearchUnavailable('The matched January comparison cannot be reconciled.') from exc
