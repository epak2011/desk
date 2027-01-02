"""Versioned reporting-only correction: qualify years against NYSE sessions.

Frozen account curves and return calculations are not changed. Original generated
CSV files are retained alongside explicit before/after hashes.
"""
import argparse,hashlib,json
from pathlib import Path
import pandas as pd
import exchange_calendars

VERSION='nyse-annual-period-qualification-v1'

def partial(start,end):
    first,last=pd.Timestamp(start),pd.Timestamp(end)
    if first.year!=last.year:raise ValueError('Annual observation crosses calendar years')
    cal=exchange_calendars.get_calendar('XNYS')
    sessions=cal.sessions_in_range(f'{first.year}-01-01',f'{first.year}-12-31')
    return first.normalize()!=pd.Timestamp(sessions[0]).tz_localize(None) or last.normalize()!=pd.Timestamp(sessions[-1]).tz_localize(None)


def apply(out):
    out=Path(out);proof=out/'annual-period-qualification.json'
    if proof.exists():return json.loads(proof.read_text())
    names=['annual-continuous-results.csv','annual-comparisons.csv','annual-summary.csv']
    raw=out/'original-generated-report';raw.mkdir(exist_ok=True)
    hashes={};sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    for name in names:
        path=out/name
        if (raw/name).exists():raise ValueError('Ambiguous existing original report snapshot')
        (raw/name).write_bytes(path.read_bytes());hashes[name]={'before':sha(path)}
    annual=pd.read_csv(out/names[0]);before=annual.partial_year.copy()
    periods=annual[['start','end']].drop_duplicates();lookup={(r.start,r.end):partial(r.start,r.end) for r in periods.itertuples()}
    annual['partial_year']=[lookup[(r.start,r.end)] for r in annual.itertuples()]
    annual.to_csv(out/names[0],index=False)
    lookup={(r.ticker,r.mode,int(r.year)):bool(r.partial_year) for r in annual.itertuples()}
    comparisons=pd.read_csv(out/names[1]);comparisons['partial_year']=[lookup[(r.ticker,r.mode,int(r.year))] for r in comparisons.itertuples()];comparisons.to_csv(out/names[1],index=False)
    summary=pd.read_csv(out/names[2])
    flags={}
    for key,group in comparisons.groupby(['mode','year','benchmark','common_2021_start']):flags[(key[0],int(key[1]),key[2],'common_2021_start' if key[3] else 'later_available_history')]=bool(group.partial_year.any())
    summary['includes_partial_year']=[flags[(r.mode,int(r.year),r.benchmark,r.cohort)] for r in summary.itertuples()];summary.to_csv(out/names[2],index=False)
    # Verify that correction changes flags only, never numeric performance cells.
    for name in names:
        old=pd.read_csv(raw/name);new=pd.read_csv(out/name);flag='includes_partial_year' if name==names[2] else 'partial_year'
        pd.testing.assert_frame_equal(old.drop(columns=flag),new.drop(columns=flag),check_exact=False,rtol=1e-14,atol=1e-12)
        hashes[name]['after']=sha(out/name)
    result={'status':'passed','version':VERSION,'scope':'Reporting metadata only; return numbers, account curves, trades and outcome counts unchanged','rows_corrected':int((before!=annual.partial_year).sum()),'reason':'The archived SPY calendar ends November 5, 2026; its final observed bar is not the final NYSE session of 2026.','originals':'original-generated-report','files':hashes,'source_sha256':sha(Path(__file__))}
    proof.write_text(json.dumps(result,indent=2)+'\n');return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);a=p.parse_args();print(json.dumps(apply(a.out)))
