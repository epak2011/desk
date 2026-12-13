"""Read-only fixed-variant momentum research, distinct from production decisions."""
import copy,gzip,hashlib,json,math
from functools import lru_cache
from pathlib import Path
from strategy_research import ResearchUnavailable
ROOT=Path(__file__).parent/'research_artifacts'
def load_artifact(stem,study_id):
 try:
  raw=(ROOT/f'{stem}.json.gz').read_bytes();m=json.loads((ROOT/f'{stem}.manifest.json').read_text())
  if hashlib.sha256(raw).hexdigest()!=m['sha256']:raise ValueError('digest')
  d=json.loads(gzip.decompress(raw))
  if d['study_id']!=study_id or d['research_only'] is not True or d['eligible_to_implement'] is not False:raise ValueError('contract')
  for w in d['windows']+d.get('head_to_head',[]):
   for r in w['results']:
    if not math.isclose(r['points'][-1]['value'],r['final_value'],abs_tol=1e-6):raise ValueError('balance')
    for c in r['comparisons'].values():
     if c['better']+c['same']+c['worse']!=c['years']:raise ValueError('annual denominator')
  return {**d,'artifact_sha256':m['sha256']}
 except (OSError,ValueError,KeyError,TypeError,EOFError) as exc:raise ResearchUnavailable('The saved momentum benchmark review is unavailable.') from exc
@lru_cache(maxsize=1)
def _saved():return load_artifact('momentum-review-v1','momentum_benchmark_review_v1')
def snapshot():return copy.deepcopy(_saved())
@lru_cache(maxsize=1)
def _academic():return load_artifact('academic-stock-v2','academic_stock_portfolios_v2')
def academic_snapshot():return copy.deepcopy(_academic())
def render(st):
 st.header('Momentum variations and strategy shortlist')
 try:d=snapshot()
 except ResearchUnavailable as exc:st.error(str(exc));return
 mode=st.selectbox('Momentum research view',['Fixed variations','Matched strategy shortlist']);windows=d['windows'] if mode=='Fixed variations' else d['head_to_head'];w=st.selectbox('Momentum comparison period',windows,format_func=lambda w:w['name'])
 names={**d['names'],**{s['id']:s['name'] for s in d['protocol']['variants']}}
 st.dataframe([{'Strategy':names[r['id']],'Annualized %':r['cagr_pct'],'Average year %':r['mean_year_pct'],'Median year %':r['median_year_pct'],'Ahead of SPY':f"{r['comparisons']['SPY']['better']}/{r['comparisons']['SPY']['years']}" if 'SPY' in r['comparisons'] else 'Benchmark / unavailable','Ahead of QQQ':f"{r['comparisons']['QQQ']['better']}/{r['comparisons']['QQQ']['years']}" if 'QQQ' in r['comparisons'] else 'Benchmark / unavailable','Monthly drawdown %':r['max_drawdown_pct']} for r in w['results']],hide_index=True)
 st.caption(d['protocol']['head_to_head_convention']);st.warning('Research only. Improving one benchmark win count did not establish reliable improvement against both. Leveraged funds target 3× DAILY returns, not 3× long-term returns.')
