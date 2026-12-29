"""Checksum-verified TQQQ research; never executes live strategy decisions."""
from pathlib import Path
from functools import lru_cache
import copy,gzip,hashlib,json
from strategy_research import ResearchUnavailable
ROOT=Path(__file__).parent/'research_artifacts'
@lru_cache(maxsize=1)
def _saved():
    try:
        raw=(ROOT/'tqqq-timing-v1.json.gz').read_bytes();meta=json.loads((ROOT/'tqqq-timing-v1.manifest.json').read_text())
        if hashlib.sha256(raw).hexdigest()!=meta['sha256']:raise ValueError('digest')
        d=json.loads(gzip.decompress(raw))
        if d['study_id']!='tqqq_entry_timing_v1' or d['research_only'] is not True or d['eligible_to_implement'] is not False:raise ValueError('flags')
        if len(d['pullback_cohorts'])!=meta['pullback_cohorts']:raise ValueError('coverage')
        for r in d['pullback_summaries']+d['prior_year_summaries']:
            for c in r['comparisons'].values():
                if c['better']+c['same']+c['worse']!=c['denominator'] or c['denominator']!=r['n']:raise ValueError('counts')
        d['artifact_sha256']=meta['sha256'];return d
    except (OSError,ValueError,KeyError,TypeError,EOFError) as exc:raise ResearchUnavailable('TQQQ timing evidence is unavailable.') from exc

def snapshot():return copy.deepcopy({k:v for k,v in _saved().items() if k!='pullback_cohorts'})

def cohorts(basis='QQQ',horizon=5,threshold=10,era='all'):
    if basis not in ['QQQ','TQQQ'] or horizon not in [1,3,5,10] or threshold not in range(5,51,5) or era not in ['all','early','later']:raise ValueError('Choose an available timing scenario.')
    d=_saved();rows=[r for r in d['pullback_cohorts'] if r['basis']==basis and r['horizon']==horizon and r['threshold']==threshold and (era=='all' or r['era']==era)]
    return copy.deepcopy(dict(study_id=d['study_id'],artifact_sha256=d['artifact_sha256'],scope=dict(basis=basis,horizon=horizon,threshold=threshold,era=era),rows=rows))

def render(st):
    st.header('TQQQ entry timing')
    try:d=snapshot()
    except ResearchUnavailable as exc:st.error(str(exc));return
    st.caption(f"$10,000 once · actual fund data through {d['data_through']} · research only")
    horizon=st.selectbox('Holding horizon (years)',d['horizons'],index=2)
    st.subheader('After negative, flat or positive years')
    st.caption('Prior QQQ calendar year: negative below −5%; flat −5% to +5%; positive above +5%. These are conditional January entries, not a waiting-policy test.')
    st.dataframe([{'Prior year':r['regime'],'January cohorts':r['n'],'Median return %':r['median_return_pct'],'Mean return %':r['mean_return_pct'],'Median ending $':r['median_ending'],'Loss %':r['loss_pct'],'Worst decline %':r['worst_drawdown_pct']} for r in d['prior_year_summaries'] if r['basis']=='QQQ' and r['horizon']==horizon],hide_index=True)
    st.subheader('Wait for a QQQ pullback, then buy TQQQ')
    st.dataframe([{'QQQ pullback %':r['threshold'],'Monthly origins':r['n'],'Better than immediate TQQQ %':r['comparisons']['TQQQ']['better_pct'],'Same %':r['comparisons']['TQQQ']['same_pct'],'Worse %':r['comparisons']['TQQQ']['worse_pct'],'Never bought':r['never_triggered'],'Median ending $':r['median_ending'],'Worst decline %':r['worst_drawdown_pct']} for r in d['pullback_summaries'] if r['basis']=='QQQ' and r['horizon']==horizon and r['era']=='all'],hide_index=True)
    for note in d['limitations']:st.caption(note)
