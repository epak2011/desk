"""Verified read-only scorecard shared by Streamlit and the public app."""
import copy
import gzip
import hashlib
import json
import math
from pathlib import Path
from strategy_research import ResearchUnavailable

ROOT=Path(__file__).parent/'research_artifacts'

def snapshot():
    try:
        raw=(ROOT/'strategy-scorecard-v1.json.gz').read_bytes()
        digest=json.loads((ROOT/'strategy-scorecard-v1.manifest.json').read_text())['sha256']
        if hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('checksum')
        d=json.loads(gzip.decompress(raw))
        if d['study_id']!='strategy-evidence-scorecard-v1' or not d['research_only'] or d['eligible_to_implement']:raise ValueError('scope')
        for panel in d['panels']:
            n=panel['end_year']-panel['start_year']+1
            for row in panel['results']:
                if row['years']!=n or len(row['annual'])!=n or len(row['points'])!=n+1:raise ValueError('period')
                value=100.
                if row['points'][0]!={'year':panel['start_year']-1,'index':100.}:raise ValueError('index base')
                for i,a in enumerate(row['annual']):
                    if a['year']!=panel['start_year']+i:raise ValueError('calendar')
                    value*=1+a['return_pct']/100
                    if not math.isclose(value,row['points'][i+1]['index'],rel_tol=1e-12):raise ValueError('index')
                for b in ['spy','qqq']:
                    c=row[b]
                    if c['observations']!=n or sum(c[k] for k in ['better','same','worse'])!=n:raise ValueError('counts')
        return {**copy.deepcopy(d),'artifact_sha256':digest}
    except (OSError,ValueError,KeyError,TypeError,EOFError) as exc:
        raise ResearchUnavailable('The reviewed strategy comparison is temporarily unavailable.') from exc

def render(st):
    st.subheader('Compare the completed strategy research')
    try:d=snapshot()
    except ResearchUnavailable as exc:st.info(str(exc));return
    p=st.selectbox('Reviewed comparison period',d['panels'],format_func=lambda p:p['id'])
    st.caption(d['capital_note'])
    st.dataframe([{'Strategy':r['name'],'Median year %':r['median_year_pct'],'Geometric annual %':r['geometric_annual_return_pct'],'Ahead of SPY':'Reference' if r['id']=='SPY' else f"{r['spy']['better']}/{r['years']}",'Ahead of QQQ':'Reference' if r['id']=='QQQ' else f"{r['qqq']['better']}/{r['years']}",'Daily drawdown %':r['daily_drawdown_pct']} for r in p['results']],hide_index=True)
    st.caption(d['observation_note']);st.info('Reviewed research only. No strategy or trade is activated.')
