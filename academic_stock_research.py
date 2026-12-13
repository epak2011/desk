"""Digest-verified author-portfolio research; never a live recommendation."""
import copy,gzip,hashlib,json
from functools import lru_cache
from pathlib import Path
from strategy_research import ResearchUnavailable
@lru_cache(maxsize=1)
def _saved():
 try:
  p=Path(__file__).parent/'research_artifacts';raw=(p/'academic-stock-v1.json.gz').read_bytes();manifest=json.loads((p/'academic-stock-v1.manifest.json').read_text())
  if hashlib.sha256(raw).hexdigest()!=manifest['sha256']:raise ValueError('digest')
  d=json.loads(gzip.decompress(raw))
  if d['study_id']!='academic_stock_portfolios_v1' or d['eligible_to_implement'] is not False:raise ValueError('flags')
  for w in d['windows']:
   for r in w['results']:
    if abs(r['points'][-1]['value']-r['final_value'])>1e-6:raise ValueError('balance')
    for c in r['comparisons'].values():
     if c['better']+c['same']+c['worse']!=c['years']:raise ValueError('counts')
  return {**d,'artifact_sha256':manifest['sha256']}
 except (OSError,ValueError,KeyError,TypeError,EOFError) as exc:raise ResearchUnavailable('Academic stock-portfolio evidence is unavailable.') from exc
def snapshot():return copy.deepcopy(_saved())
def render(st):
 st.header('Academic stock portfolios')
 try:
  from momentum_research import academic_snapshot
  d=academic_snapshot()
 except ResearchUnavailable as exc:st.error(str(exc));return
 w=st.selectbox('Academic research period',d['windows'],format_func=lambda w:w['name'])
 names={s['id']:s['name'] for s in d['protocol']['strategies']};names.update(market='US market (CRSP)',SPY='SPY',QQQ='QQQ')
 st.dataframe([{'Portfolio':names[r['id']],'Annualized %':r['cagr_pct'],'Average year %':r['mean_year_pct'],'Median year %':r['median_year_pct'],'Monthly drawdown %':r['max_drawdown_pct'],'Ending $10,000':r['final_value'],'Years ahead of SPY':f"{r['comparisons']['SPY']['better']}/{r['comparisons']['SPY']['years']}" if 'SPY' in r['comparisons'] else 'Benchmark / unavailable','Years ahead of QQQ':f"{r['comparisons']['QQQ']['better']}/{r['comparisons']['QQQ']['years']}" if 'QQQ' in r['comparisons'] else 'Benchmark / unavailable'} for r in w['results']],hide_index=True)
 st.warning('Research portfolio histories, not executable stock-selection replicas. Zero added costs/taxes. Pre-1993 US market is not SPY. No live strategy activated.')
