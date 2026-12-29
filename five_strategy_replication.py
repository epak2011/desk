"""Reviewed five-strategy replication exports; separate from the original suite."""
from pathlib import Path
from functools import lru_cache
import copy,csv,hashlib,json,math,statistics
from strategy_research import ResearchUnavailable
ROOT=Path(__file__).parent
DATA=ROOT/'research_artifacts/five-strategy-tests-v1'
WINDOWS=[('common_completed','2008–2025'),('early_completed','2008–2017 · fresh start'),('later_completed','2018–2025 · fresh start')]
HOLD_NAMES={'equal5':'Five assets · monthly equal-weight','equal_equity':'SPY/EFA · monthly 50/50','equal_sector':'Nine sectors · monthly equal-weight','SPY':'SPY buy and hold'}
@lru_cache(maxsize=1)
def _snapshot():
    try:
        digests=json.loads((DATA/'artifact-sha256.json').read_text())
        for name,digest in digests.items():
            if hashlib.sha256((DATA/name).read_bytes()).hexdigest()!=digest:raise ValueError('digest')
        s=json.loads((DATA/'summary.json').read_text());protocol=json.loads((ROOT/'research/five-strategy-tests-v1/protocol.json').read_text())
        if hashlib.sha256((ROOT/'research/five-strategy-tests-v1/protocol.json').read_bytes()).hexdigest()!=s['protocol_sha256']:raise ValueError('protocol')
        if hashlib.sha256((ROOT/'scripts/published_suite/run_suite.py').read_bytes()).hexdigest()!=s['rule_source_sha256']:raise ValueError('rule source')
        annual=list(csv.DictReader((DATA/'annual-gaps.csv').open()));windows=[]
        if len(s['summaries'])!=15 or s['blocked'] or s['download_failed']:raise ValueError('coverage')
        for wid,label in WINDOWS:
            results=[]
            for row in (r for r in s['summaries'] if r['window']==wid):
                r=copy.deepcopy(row);records={};years=None
                for name,control in [('hold',r['hold_control']),('spy','SPY'),('qqq','QQQ')]:
                    records[name]=[a for a in annual if a['window']==wid and a['strategy']==r['strategy'] and a['control']==control]
                    y=[int(a['year']) for a in records[name]]
                    if y!=sorted(set(y)) or (years is not None and years!=y):raise ValueError('years')
                    years=y;counts=r['vs_'+name]
                    if len(y)!=counts['years'] or sum(counts[k] for k in ['better','same','worse'])!=len(y):raise ValueError('counts')
                    for k in ['better','same','worse']:
                        if sum(a['classification']==k for a in records[name])!=counts[k]:raise ValueError('classification count')
                    gaps=[]
                    for a in records[name]:
                        g=float(a['strategy_return_pct'])-float(a['control_return_pct']);gaps.append(g)
                        if abs(g-float(a['gap_pp']))>1e-8 or a['classification']!=('better' if g>.01 else 'worse' if g<-.01 else 'same'):raise ValueError('gap')
                    if abs(statistics.mean(gaps)-counts['mean_gap_pp'])>1e-8 or abs(statistics.median(gaps)-counts['median_gap_pp'])>1e-8:raise ValueError('gap stats')
                balances={k:10000. for k in ['strategy','hold','spy','qqq']};points=[dict(period='Start',**balances)];year_rows=[]
                for i,y in enumerate(years):
                    sr=float(records['hold'][i]['strategy_return_pct']);values={'strategy':sr,**{k:float(records[k][i]['control_return_pct']) for k in ['hold','spy','qqq']}}
                    for key,v in values.items():balances[key]*=1+v/100
                    points.append(dict(period=str(y),**balances));year_rows.append(dict(year=y,**{k+'_return_pct':v for k,v in values.items()},**{k+'_gap_pp':float(records[k][i]['gap_pp']) for k in ['hold','spy','qqq']}))
                for key,value in balances.items():
                    if not math.isfinite(value) or abs(value-r[key+'_final_value'])>1e-6:raise ValueError('wealth')
                r.update(hold_name=HOLD_NAMES[r['hold_control']],points=points,annual=year_rows,strategy_mean_year_pct=statistics.mean(v['strategy_return_pct'] for v in year_rows),strategy_median_year_pct=statistics.median(v['strategy_return_pct'] for v in year_rows))
                results.append(r)
            if len(results)!=5:raise ValueError('strategy coverage')
            windows.append(dict(id=wid,label=label,start=results[0]['start'],end=results[0]['end'],results=results))
        audit=json.loads((DATA/'ledger-audit.json').read_text())
        if audit['passed'] is not True or audit['max_terminal_error_usd']>.01:raise ValueError('ledger audit')
        return dict(schema_version=1,study_id='five_strategy_replication_v1',research_only=True,eligible_to_implement=False,initial_capital=10000,artifact_sha256=digests['summary.json'],protocol=protocol,coverage=s['coverage'],download_vintage=s['download_vintage'],windows=windows,review=dict(export_records=504,account_comparisons=45,export_arithmetic='Independently checked by Codex against saved annual exports: digests, dates, counts, gaps and terminal compounding.',source_ledger_audit='Grok-reported independent cash/share ledger check; saved audit passed.',source_price_verification='Exact raw source CSVs are not present in the review checkout; no independent source-price certification is claimed.'),limitations=['Research-only ETF adaptations, not exact replications of academic papers or institutional funds.','This source vintage ends December 31, 2025; no 2026 result is included.','Each displayed window restarts with $10,000; do not splice its balances into another window.','Cash yield, transaction costs and taxes are zero. Actual ETF expenses remain embedded in adjusted prices.','Chart observations are calendar-year-end balances; reported drawdowns use daily closing marks and omit intraday lows.','The matched hold controls for diversified and sector portfolios rebalance monthly; they are distinct from SPY and QQQ buy and hold.'])
    except (OSError,ValueError,KeyError,TypeError,StopIteration,ZeroDivisionError) as exc:raise ResearchUnavailable('The reviewed five-strategy evidence cannot be reconciled.') from exc

def snapshot():return copy.deepcopy(_snapshot())

def render(st):
    try:d=snapshot()
    except ResearchUnavailable as exc:st.error(str(exc));return
    st.subheader('Reviewed replication · five published strategy adaptations')
    st.caption(d['limitations'][1]);w=st.selectbox('Replication period',d['windows'],format_func=lambda w:w['label'])
    st.dataframe([{'Strategy':r['name'],'Ending $10,000':r['strategy_final_value'],'Matched hold':r['hold_final_value'],'SPY':r['spy_final_value'],'QQQ':r['qqq_final_value'],'Years ahead SPY':f"{r['vs_spy']['better']}/{r['vs_spy']['years']}",'Years ahead QQQ':f"{r['vs_qqq']['better']}/{r['vs_qqq']['years']}"} for r in w['results']],hide_index=True)
    st.caption(d['review']['source_price_verification'])
