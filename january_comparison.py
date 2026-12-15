"""Matched January-basket view. Summaries stay backend-owned; frozen inputs unchanged."""
import copy, math, statistics
from functools import lru_cache
import momentum_research, strategy_coverage
from strategy_research import ResearchUnavailable
IDS=['top1','top3','top5','SPY','QQQ']
NAMES={'top1':'Top 1','top3':'Top 3','top5':'Top 5','SPY':'SPY','QQQ':'QQQ'}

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

@lru_cache(maxsize=512)
def _comparison(lo,hi,period):
 rows,digest,scope=_ytd() if period=='ytd' else _history(lo,hi)
 for r in rows:
  r['comparisons']={}
  for b in ['SPY','QQQ']:
   control=next(v for v in rows if v['id']==b)
   gaps=[a['return_pct']-c['return_pct'] for a,c in zip(r['annual'],control['annual'])] if not scope['partial'] else []
   r['comparisons'][b]=dict(final_gap=r['final_value']-control['final_value'],better=sum(g>.01 for g in gaps),same=sum(abs(g)<=.01 for g in gaps),worse=sum(g<-.01 for g in gaps),years=len(gaps))
 return dict(study_id='january_winners_comparison_v1',research_only=True,eligible_to_implement=False,initial_capital=10000,available_start_year=2001,available_end_year=2025,source_sha256=digest,scope=scope,results=rows,rules=['At the final December trading close, rank eligible historical S&P 500 stocks by the previous calendar year’s total return.','Exclude stocks whose prior-year return was 200% or more.','At the first January trading close, own the highest-ranked 1, 3 or 5 eligible stocks. Top 3 and Top 5 start equally weighted.','Hold until the next January rebalance. Documented acquisitions convert to cash or successor shares; cash waits until rebalance.','SPY and QQQ are buy-and-hold total-return benchmarks on the same period and starting capital. No added money, commissions or taxes.'],limitations=['Historical membership, prices and corporate-action reconstruction remain conditional research inputs, not a globally vendor-certified investable universe.','These rules were developed through historical exploration. Historical outperformance is not a forecast.','Custom year ranges supply month-end drawdowns. Exact previously saved full windows also retain their daily drawdowns; the basis is explicitly labelled.'])

def comparison(start_year=2001,end_year=2025,period='history'):
 if period not in ['history','ytd']:raise ValueError('Choose completed years or 2026 YTD.')
 if period=='history' and not 2001<=start_year<=end_year<=2025:raise ValueError('Choose start and end years from 2001 through 2025, with start no later than end.')
 try:return copy.deepcopy(_comparison(start_year,end_year,period))
 except (AssertionError,KeyError,StopIteration,TypeError,ZeroDivisionError) as exc:raise ResearchUnavailable('The matched January comparison cannot be reconciled.') from exc
