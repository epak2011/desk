"""Canonical immutable evidence for five published-strategy ETF adaptations."""
from pathlib import Path
from functools import lru_cache
import copy,gzip,hashlib,json
from strategy_research import ResearchUnavailable
ROOT=Path(__file__).parent/'research_artifacts'
@lru_cache(maxsize=1)
def _saved():
 try:
  raw=(ROOT/'published-suite-v1.json.gz').read_bytes();m=json.loads((ROOT/'published-suite-v1.manifest.json').read_text())
  if hashlib.sha256(raw).hexdigest()!=m['sha256']:raise ValueError('digest')
  d=json.loads(gzip.decompress(raw))
  if d['study_id']!='published_strategies_v1' or d['research_only'] is not True or d['eligible_to_implement'] is not False:raise ValueError('flags')
  ids={s['id'] for s in d['protocol']['strategies']}
  if len(ids)!=5 or len(d['windows'])!=3:raise ValueError('coverage')
  for w in d['windows']:
   if len(w['results'])!=10:raise ValueError('controls')
   for r in w['results']:
    if abs(r['points'][-1]['value']-r['final_value'])>1e-6:raise ValueError('final value')
    if r['id'] in ids:
     for v in r['comparisons'].values():
      if v['better']+v['same']+v['worse']!=v['denominator']:raise ValueError('annual denominator')
     for groups in r['rolling'].values():
      for v in groups:
       if v['better']+v['same']+v['worse']!=v['cohorts']:raise ValueError('cohort denominator')
  d['artifact_sha256']=m['sha256'];return d
 except (OSError,ValueError,KeyError,TypeError,EOFError) as exc:raise ResearchUnavailable('The published-strategy evidence is unavailable.') from exc
def _without_ledgers(r):
 r={k:v for k,v in r.items() if k!='ledger'}
 if 'rolling' in r:r['rolling']={key:[{k:v for k,v in row.items() if k!='ledger'} for row in groups] for key,groups in r['rolling'].items()}
 return r
def snapshot():
 d=_saved();return copy.deepcopy({**d,'windows':[{**w,'results':[_without_ledgers(r) for r in w['results']]} for w in d['windows']],'extended':[{**w,'results':[_without_ledgers(r) for r in w['results']]} for w in d['extended']]})
def detail(strategy,window):
 d=_saved()
 if strategy not in {s['id'] for s in d['protocol']['strategies']} or window not in {'common','early','later'}:raise ValueError('Unsupported saved research scope.')
 r=next(r for w in d['windows'] if w['id']==window for r in w['results'] if r['id']==strategy)
 return copy.deepcopy({'study_id':d['study_id'],'artifact_sha256':d['artifact_sha256'],'strategy':strategy,'window':window,'result':r})
def render(st):
 st.header('Published strategy research')
 from five_strategy_replication import render as render_replication
 render_replication(st)
 try:d=snapshot()
 except ResearchUnavailable as exc:st.error(str(exc));return
 names={s['id']:s['name'] for s in d['protocol']['strategies']};w=st.selectbox('Research period',['common','early','later'],format_func=lambda s:{'common':'2008–2025','early':'2008–2017','later':'2018–2025'}[s])
 rows=next(x['results'] for x in d['windows'] if x['id']==w)
 st.dataframe([{'Strategy':names.get(r['id'],d['controls'].get(r['id'],r['id'])),'Ending $10,000':r['final_value'],'Annualized %':r['cagr_pct'],'Average year %':r['mean_year_pct'],'Median year %':r['median_year_pct'],'Worst decline %':r['max_drawdown_pct']} for r in rows],hide_index=True)
 st.warning('Research-only ETF adaptations, not institutional fund replicas. No five-strategy return winner over SPY/QQQ in the common sample; reduced drawdowns are a separate goal. Cash earns 0%; actual fund expenses are already embedded.')
