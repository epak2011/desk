"""Independent raw-path reconciliation, without market-data downloads."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]


def verify(archive, report):
    artifact=json.loads((report/'scorecard.json').read_text())
    rows={r['id']:r for r in artifact['panels'][0]['results']}
    proof=[];fresh={};risk={};raws={}
    for key in ['SPY','QQQ','TQQQ','SPXL','top1','top3','top5']:
        if key.startswith('top'):
            path=archive/f'outputs/january-baskets-2000s/daily-{key}-2000-2025-close.csv.gz'
            raw=pd.read_csv(path,parse_dates=['date']).set_index('date')['value']
        else:
            folder='published-strategy-suite' if key in ['SPY','QQQ'] else 'etf-strategy-lab'
            path=archive/f'outputs/{folder}/provider/{key}.csv'
            raw=pd.read_csv(path,parse_dates=['Date']).set_index('Date')['Adj Close']
        if raw.index.has_duplicates or not raw.index.is_monotonic_increasing or not np.isfinite(raw).all() or (raw<=0).any():
            raise ValueError('Invalid price path: '+key)
        raws[key]=raw
        maxerr=0.
        for record in rows[key]['annual']:
            y=record['year'];before=raw.loc[:f'{y-1}-12-31'];during=raw.loc[f'{y}-01-01':f'{y}-12-31']
            if before.empty or during.empty:raise ValueError('Missing endpoint')
            actual=(during.iloc[-1]/before.iloc[-1]-1)*100
            maxerr=max(maxerr,abs(actual-record['return_pct']))
        if maxerr>1e-7:raise ValueError(f'Annual saved/raw mismatch {key}: {maxerr}')
        for panel in artifact['panels']:
            start,end=panel['start_year'],panel['end_year']
            if key not in {r['id'] for r in panel['results']}:continue
            before=raw.loc[:f'{start-1}-12-31'];during=raw.loc[f'{start}-01-01':f'{end}-12-31']
            if before.empty:continue
            values=np.r_[before.iloc[-1],during.to_numpy()]
            risk.setdefault(f'{start}-{end}',{})[key]=float(np.min(values/np.maximum.accumulate(values)-1)*100)
        proof.append(dict(id=key,source=str(path.relative_to(archive)),source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),annual_observations=15,max_annual_error_pp=maxerr))
    # A separately labelled, genuinely fresh first-January-close passive account.
    # Do not substitute these balances into the continuing January stock tapes.
    calendar=raws['SPY'].loc['2011-01-01':'2025-12-31'].index
    for key in ['SPY','QQQ','TQQQ','SPXL']:
        path=raws[key].reindex(calendar)
        if path.isna().any():raise ValueError('Fresh benchmark sessions differ')
        units=10000/float(path.iloc[0]);curve=units*path
        scalar=10000.
        for prev,current in zip(path.iloc[:-1],path.iloc[1:]):scalar*=float(current)/float(prev)
        if not np.isclose(scalar,curve.iloc[-1],rtol=1e-12,atol=1e-7):raise ValueError('Scalar/vector endpoint mismatch')
        fresh[key]=dict(start=str(calendar[0].date()),end=str(calendar[-1].date()),initial=10000.,ending=float(curve.iloc[-1]),max_daily_drawdown_pct=float((curve/curve.cummax()-1).min()*100),sessions=len(curve))
    receipt=dict(status='passed',scope='Seven raw daily paths reconcile saved annual results. Four passive ETF fresh-close accounts independently reconstructed; not forecast/untouched-holdout validation.',paths=proof,matched_daily_drawdowns=risk,fresh_first_january_close_etf_accounts=fresh)
    (report/'independent-raw-verification.json').write_text(json.dumps(receipt,indent=2)+'\n')
    return receipt


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--archive',type=Path,required=True);p.add_argument('--report',type=Path,required=True);a=p.parse_args()
    d=verify(a.archive,a.report);print(json.dumps({'status':d['status'],'paths':len(d['paths']),'fresh_etf_accounts':d['fresh_first_january_close_etf_accounts']}))
