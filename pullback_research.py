"""Read-only index pullback research, distinct from production timing rules."""
from pathlib import Path
from functools import lru_cache
import copy,gzip,hashlib,json
from strategy_research import ResearchUnavailable
ROOT=Path(__file__).parent/'research_artifacts'
@lru_cache(maxsize=1)
def _saved():
 try:
  raw=(ROOT/'pullback-v1.json.gz').read_bytes();manifest=json.loads((ROOT/'pullback-v1.manifest.json').read_text())
  if hashlib.sha256(raw).hexdigest()!=manifest['sha256']:raise ValueError('digest')
  d=json.loads(gzip.decompress(raw))
  if d['study_id']!='index_pullback_v1' or d['research_only'] is not True or d['eligible_to_implement'] is not False or len(d['results'])!=36:raise ValueError('contract')
  for g in d['results']:
   if [r['threshold'] for r in g['summary']]!=list(range(5,51,5)):raise ValueError('threshold coverage')
   for r in g['summary']:
    if r['better']+r['same']+r['worse']!=r['cohorts'] or r['never_entered']>r['cohorts']:raise ValueError('counts')
  d['artifact_sha256']=manifest['sha256'];return d
 except (OSError,ValueError,KeyError,TypeError,EOFError) as exc:raise ResearchUnavailable('The saved pullback study is unavailable.') from exc
def snapshot():
 d=_saved();return copy.deepcopy({**d,'results':[{k:v for k,v in g.items() if k!='cohorts'} for g in d['results']]})
def cohorts(ticker,years,threshold,era):
 d=_saved()
 if ticker not in ['SPY','QQQ'] or years not in [1,3,5] or threshold not in range(5,51,5) or era not in ['all','since_2011']:raise ValueError('Unsupported saved cohort scope.')
 g=next(g for g in d['results'] if g['ticker']==ticker and g['years']==years and g['era']==era and g['lookback']=='252')
 return {'study_id':d['study_id'],'artifact_sha256':d['artifact_sha256'],'ticker':ticker,'years':years,'threshold':threshold,'era':era,'cohorts':copy.deepcopy([r for r in g['cohorts'] if r['threshold']==threshold])}
def render(st):
 try:d=snapshot()
 except ResearchUnavailable as exc:st.error(str(exc));return
 st.header('Buy the pullback')
 st.caption('Wait for a closing-price decline from a trailing 252-session high; buy next open, then hold to the same endpoint. No forced purchase; uninvested cash remains in results.')
 ticker=st.selectbox('Index fund',['QQQ','SPY']);years=st.selectbox('Holding horizon (years)',[3,1,5]);era=st.selectbox('Starting-date sample',['all','since_2011'])
 g=next(g for g in d['results'] if g['ticker']==ticker and g['years']==years and g['era']==era and g['lookback']=='252')
 st.dataframe(g['summary'],hide_index=True)
 st.warning('Overlapping starting-date cohorts are dependent. These percentages are not percentages of stocks or independent trials. Research only.')
