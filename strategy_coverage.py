"""Read-only, separately dated 2026 snapshots; no trading effects."""
import copy,gzip,hashlib,json,math
from functools import lru_cache
from pathlib import Path
from strategy_research import ResearchUnavailable
ROOT=Path(__file__).parent/'research_artifacts'

def load(directory=ROOT):
 try:
  raw=(directory/'strategy-2026-ytd-v1.json.gz').read_bytes();m=json.loads((directory/'strategy-2026-ytd-v1.manifest.json').read_text());assert hashlib.sha256(raw).hexdigest()==m['sha256']
  d=json.loads(gzip.decompress(raw));assert d['study_id']=='strategy_2026_ytd_v1' and d['research_only'] is True and d['eligible_to_implement'] is False
  assert {g['id'] for g in d['groups']}=={'funds','academic','variants','published','january'}
  for g in d['groups']:
   assert g['partial_year'] is True and g['completed_years']==0 and '2026-01-01'<=g['start']<g['end']<=d['latest_fund_session']<=d['as_of'][:10]<'2027-01-01'
   assert {'SPY','QQQ'} <= {r['id'] for r in g['results']}
   for r in g['results']:
    assert math.isfinite(r['total_return_pct']) and math.isclose(r['final_value'],10000*(1+r['total_return_pct']/100),abs_tol=1e-6)
    assert r['points'][-1]['date']<=g['end'] and math.isclose(r['points'][-1]['value'],r['final_value'],abs_tol=1e-6)
    for b in ['SPY','QQQ']:
     c=next(v for v in g['results'] if v['id']==b);assert math.isclose(r['gap_'+b.lower()+'_pp'],r['total_return_pct']-c['total_return_pct'],abs_tol=1e-8)
  return {**d,'artifact_sha256':m['sha256']}
 except (OSError,ValueError,KeyError,TypeError,EOFError,AssertionError) as exc:raise ResearchUnavailable('The separately dated 2026 comparison is unavailable.') from exc
@lru_cache(maxsize=1)
def _saved():return load()
def snapshot():return copy.deepcopy(_saved())
def render(st):
 st.header('2026 year-to-date research')
 try:d=snapshot()
 except ResearchUnavailable as exc:st.error(str(exc));return
 g=st.selectbox('2026 strategy category',d['groups'],format_func=lambda g:g['title']);st.caption(f"{g['start']}–{g['end']} · partial year · excluded from complete-year win counts")
 st.dataframe([{'Strategy':r['name'],'YTD return %':r['total_return_pct'],'Gap vs SPY pp':r['gap_spy_pp'],'Gap vs QQQ pp':r['gap_qqq_pp'],'Drawdown %':r['max_drawdown_pct']} for r in g['results']],hide_index=True);st.caption(g['execution']);st.caption(g['note'])
