"""Read-only, versioned January basket evidence shared by Streamlit and API."""
from pathlib import Path
from functools import lru_cache
import copy,gzip,hashlib,json,math,statistics
from strategy_research import ResearchUnavailable
ARTIFACTS=Path(__file__).parent/'research_artifacts'

def load_snapshot(directory=ARTIFACTS):
 try:
  raw=(directory/'standalone-january-v1.json.gz').read_bytes();manifest=json.loads((directory/'standalone-january-v1.manifest.json').read_text());digest=hashlib.sha256(raw).hexdigest()
  if digest!=manifest['sha256']:raise ValueError('digest')
  d=json.loads(gzip.decompress(raw))
  if d['schema_version']!=1 or d['study_id']!='january_top_baskets_lt200_v1' or d['research_only'] is not True or d['eligible_to_implement'] is not False:raise ValueError('contract')
  if [p['id'] for p in d['periods']]!=['2000-2025','2010-2025','2020-2025','2000-2009']:raise ValueError('periods')
  for p in d['periods']:
   years=list(range(p['start_year'],p['end_year']+1))
   if [a['year'] for a in p['annual_returns']]!=years or p['years']!=len(years):raise ValueError('calendar')
   if [r['id'] for r in p['results']]!=['top1','top3','top5','spy','qqq']:raise ValueError('strategies')
   for r in p['results']:
    a=[v[r['id']] for v in p['annual_returns']]
    if not all(isinstance(v,(float,int)) and math.isfinite(v) for v in a):raise ValueError('returns')
    expected={'median_annual_return_pct':statistics.median(a),'average_annual_return_pct':statistics.mean(a),'best_year_return_pct':max(a),'worst_year_return_pct':min(a),'positive_years':sum(v>0 for v in a),'years':len(a),'best_year':years[a.index(max(a))],'worst_year':years[a.index(min(a))]}
    if any(not math.isclose(r[k],v,rel_tol=1e-12,abs_tol=1e-10) for k,v in expected.items()):raise ValueError('statistics')
  d['artifact_sha256']=digest;return d
 except (OSError,ValueError,KeyError,TypeError,EOFError) as e:raise ResearchUnavailable('The saved standalone comparison is unavailable. No substitute results are shown.') from e

@lru_cache(maxsize=1)
def _saved():return load_snapshot()
def snapshot():return copy.deepcopy(_saved())

def render(st):
 render_review(st)
 st.header('January winners versus SPY and QQQ')
 try:d=snapshot()
 except ResearchUnavailable as e:st.error(str(e));return
 st.caption(f"Research saved {d['as_of']} · observations through {d['data_end']} · research only")
 selected=st.selectbox('Comparison period',[p['id'] for p in d['periods']],key='standalone_period')
 p=next(p for p in d['periods'] if p['id']==selected)
 st.write(f"{p['years']} annual observations · dividends reinvested · zero costs/taxes")
 st.dataframe([{'Strategy':r['name'],'Median year (%)':r['median_annual_return_pct'],'Average year (%)':r['average_annual_return_pct'],'Best year (%)':r['best_year_return_pct'],'Worst year (%)':r['worst_year_return_pct'],'Positive years':f"{r['positive_years']}/{r['years']}"} for r in p['results']],hide_index=True,use_container_width=True)
 st.caption(d['metric_note']);st.caption(d['period_note'])
 with st.expander('Exact rule and assumptions'):
  for rule in d['rules']:st.write('• '+rule)
  for limitation in d['limitations']:st.caption(limitation)
 with st.expander('Year-by-year returns'):st.dataframe(p['annual_returns'],hide_index=True,use_container_width=True)
 st.download_button('Download saved comparison',json.dumps(d,indent=2),file_name='january-standalone-comparison.json',mime='application/json')
 st.caption('Evidence version: '+d['artifact_sha256'])

def load_review(directory=ARTIFACTS):
 try:
  raw=(directory/'january-final-review-v1.json.gz').read_bytes()
  manifest=json.loads((directory/'january-final-review-v1.manifest.json').read_text())
  digest=hashlib.sha256(raw).hexdigest()
  if digest!=manifest['sha256']:raise ValueError('digest')
  d=json.loads(gzip.decompress(raw))
  if d['study_id']!='january_macro_selector_final_v1' or d['schema_version']!=1 or d['research_only'] is not True or d['eligible_to_implement'] is not False or d['review_complete'] is not True:raise ValueError('contract')
  if [r['year'] for r in d['annual_returns']]!=list(range(2005,2026)):raise ValueError('years')
  for s in d['scorecard']:
   values=[r[s['policy']] for r in d['annual_returns']]
   spy=[r['SPY'] for r in d['annual_returns']]
   top3=[r['Top 3'] for r in d['annual_returns']]
   if not all(math.isfinite(v) for v in values):raise ValueError('returns')
   checks={'years':21,'mean_year_pct':statistics.mean(values),'median_year_pct':statistics.median(values),'positive_years':sum(v>0 for v in values),'worst_year_pct':min(values),'annual_wins_spy':sum(v-b>.1 for v,b in zip(values,spy)),'wins_top3':sum(v-b>.1 for v,b in zip(values,top3)),'ties_top3':sum(abs(v-b)<=.1 for v,b in zip(values,top3)),'losses_top3':sum(v-b<-.1 for v,b in zip(values,top3))}
   if any(not math.isclose(s[k],v,abs_tol=1e-9) for k,v in checks.items()):raise ValueError('statistics')
  p=d['primary'];s=next(s for s in d['scorecard'] if s['policy']=='Macro selector')
  if any(p[k]!=s[k] for k in ['wins_top3','ties_top3','losses_top3']):raise ValueError('primary')
  if p['switch_wins']+p['switch_losses']!=p['switch_years'] or p['switch_years']!=3:raise ValueError('switches')
  d['artifact_sha256']=digest
  return d
 except (OSError,ValueError,KeyError,TypeError,EOFError,StopIteration) as e:raise ResearchUnavailable('The final strategy review could not be verified.') from e

@lru_cache(maxsize=1)
def _review():return load_review()
def review_snapshot():return copy.deepcopy(_review())
def render_review(st):
 try:d=review_snapshot()
 except ResearchUnavailable as e:st.warning(str(e));return
 st.subheader('Final macro-selector review')
 st.warning(d['decision'])
 st.write(d['summary'])
 p=d['primary'];st.write(f"2005–2025 · 21 years: {p['wins_top3']} better / {p['ties_top3']} same / {p['losses_top3']} worse versus fixed Top 3. Counts are years, not stocks.")
 with st.expander('Final validation evidence and product decision'):
  for text in d['findings']+d['product_decision']+d['limitations']:st.write('• '+text)
  st.table([{'Policy':r['policy'],'Median year (%)':r['median_year_pct'],'Mean year (%)':r['mean_year_pct'],'Years ahead of SPY':f"{r['annual_wins_spy']}/21",'Worst daily decline (%)':r['max_drawdown_pct']} for r in d['scorecard']])
  st.caption(d['scope']['execution'])
  st.caption(d['current']['actual_picks'])
  st.caption('Final review saved '+d['as_of']+' · '+d['artifact_sha256'])
