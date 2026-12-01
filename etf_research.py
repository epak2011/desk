"""Saved fund research; identical evidence for API and Streamlit."""
import copy
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from strategy_research import ResearchUnavailable

ARTIFACTS = Path(__file__).parent / 'research_artifacts'

@lru_cache(maxsize=1)
def _saved():
    try:
        raw = (ARTIFACTS / 'etf-lab-v1.json').read_bytes()
        manifest = json.loads((ARTIFACTS / 'etf-lab-v1.manifest.json').read_text())
        if hashlib.sha256(raw).hexdigest() != manifest['sha256']:
            raise ValueError('digest')
        d = json.loads(raw)
        if d['study_id'] != 'etf_accumulation_v1' or d['research_only'] is not True or d['eligible_to_implement'] is not False:
            raise ValueError('contract')
        if len(d['windows']) != 6 or any(len(w['results']) != 18 for w in d['windows']):
            raise ValueError('incomplete comparison')
        return d
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ResearchUnavailable('Saved fund comparisons are unavailable.') from exc

def snapshot():
    return copy.deepcopy(_saved())

def render(st):
    from fund_simulator import render as render_builder
    render_builder(st)
    st.divider()
    import pandas as pd
    st.header('Fund strategy lab')
    try:
        d = snapshot()
    except ResearchUnavailable as exc:
        st.error(str(exc))
        return
    st.caption(d['attribution'])
    window = st.selectbox('Fund comparison period', [w['window'] for w in d['windows']])
    w = next(w for w in d['windows'] if w['window'] == window)
    name = st.selectbox('Fund portfolio', list(dict.fromkeys(r['name'] for r in w['results'])), index=1)
    focus = [r for r in w['results'] if r['name'] == name]
    lines = {}
    for r in focus + [w['results'][0], w['results'][2]]:
        lines[f"{r['name']} · {r['frequency']}"] = pd.Series({p['date']: p['value'] for p in r['points']})
    st.line_chart(pd.DataFrame(lines))
    st.dataframe([{'Portfolio': r['name'], 'Purchases': r['frequency'], 'Ending value': r['final_value'], 'Gap vs monthly QQQ': r['gap_qqq'], 'Median year %': r['median_year_pct'], 'Mean year %': r['mean_year_pct'], 'Worst drawdown %': r['max_drawdown_pct']} for r in w['results']], hide_index=True)
    with st.expander('Funding, rules and limits'):
        for rule in d['protocol']:
            st.write(rule)
