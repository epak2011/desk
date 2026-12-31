"""Daily free-price research refresh. No models, messages, orders or archived-file writes."""
import concurrent.futures
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import annual_january
import annual_january_sources as sources
import january_selections
import january_ledger
import research_refresh as store


def observed(ticker,start,end):
    data=sources.price(ticker,start,end)['adjusted_closes']
    if end not in data:raise ValueError('Latest completed session missing')
    return data


def sessions(start,end):
    import exchange_calendars as xcals
    cal=xcals.get_calendar('XNYS',start=start,end=str(int(end[:4])+1)+'-02-01')
    return [str(d.date()) for d in cal.sessions_in_range(start,end)]


def fetch_many(tickers,start,end):
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        return dict(zip(tickers,executor.map(lambda t:observed(t,start,end),tickers),strict=True))


def fund_snapshot(expected,now):
    tickers=['SPY','QQQ','SPXL','TQQQ']; days=sessions('2011-01-03',expected)
    quotes=fetch_many(tickers,days[0],expected)
    payload={'tickers':tickers,'dates':days,'prices':[[quotes[t][d] for t in tickers] for d in days], 'start':days[0],'end':expected}
    store.validate_prices(payload)
    return payload,{'data_through':expected,'start':days[0],'generated_at':now.isoformat(),'basis':'Actual ETF adjusted closing prices; expenses, distributions and financing effects embedded','source':'Yahoo Finance daily adjusted closes','source_urls':[f'https://finance.yahoo.com/quote/{t}/history/' for t in tickers]}


def january_definitions(expected):
    definitions=[r for r in january_selections.snapshot()['rows'] if r['year']==2026]
    if len(definitions)!=1:raise ValueError('Verified 2026 selection seed missing')
    for year in range(2027,int(expected[:4])+1):
        saved=annual_january.load(year)
        if not saved:raise ValueError('Annual selection not published')
        entry=saved['planned_entry_date']
        cal=store.calendar(year)
        if datetime.fromisoformat(saved['published_at'])>cal.session_close(entry).to_pydatetime():
            raise ValueError('Annual list was not available by the planned entry close')
        definitions.append({'year':year,'ranking_year':year-1,'ranked_as_of':saved['ranked_as_of'],'purchase_date':entry,
                            **{f'top{n}':saved['rankings'][:n] for n in (1,3,5)}})
    for row in definitions:
        cal=store.calendar(row['year'])
        row['year_end']=str(cal.sessions_in_range(f"{row['year']}-12-01",f"{row['year']}-12-31")[-1].date())
    return definitions


def january_snapshot(expected,now):
    definitions=january_definitions(expected)
    start=definitions[0]['purchase_date']; days=sessions(start,expected)
    tickers=sorted({'SPY','QQQ'}|{v['ticker'] for r in definitions for v in r['top5']})
    raw=(Path(__file__).resolve().parents[1]/'research_artifacts/january-corporate-actions-v1.json').read_bytes()
    manifest=json.loads((Path(__file__).resolve().parents[1]/'research_artifacts/january-corporate-actions-v1.manifest.json').read_text())
    if hashlib.sha256(raw).hexdigest()!=manifest['sha256']:raise ValueError('Corporate-action archive digest mismatch')
    archived=json.loads(raw)
    quotes=fetch_many([t for t in tickers if t not in archived['prices']],start,expected)
    quotes.update({t:p for t,p in archived['prices'].items() if t in tickers})
    events=[e for e in archived['events'] if start<=e['date']<=expected]
    result=january_ledger.replay(quotes,definitions,days,events=events)
    validate_ledger(result)
    evidence={'prices':quotes,'dates':days,'selections':definitions,'events':events,'corporate_action_evidence_sha256':manifest['sha256']}
    digest=hashlib.sha256(json.dumps(evidence,sort_keys=True,allow_nan=False).encode()).hexdigest()
    payload={**evidence,'data_through':expected,'generated_at':now.isoformat(),'source_sha256':digest}
    return payload,{'data_through':expected,'start':start,'generated_at':now.isoformat(),'basis':january_ledger.BASIS,'source_sha256':digest,'accounts':5,'reconciled_sessions':len(days)}


def validate_ledger(result):
    import math
    days=None
    for row in result['results']:
        dates=[p['date'] for p in row['points']]
        if days is None:days=dates
        if dates!=days:raise ValueError('Account dates do not match')
        for point,ledger in zip(row['points'],row['ledger'],strict=True):
            holdings=sum(h['units']*h['adjusted_price'] for h in ledger['holdings'])
            if ledger['cash']< -1e-7 or not math.isclose(holdings+ledger['cash'],point['value'],abs_tol=1e-6):raise ValueError('Holdings and cash do not reconcile')
        if not math.isclose(row['final_value'],row['ledger'][-1]['value'],abs_tol=1e-6):raise ValueError('Ending balance mismatch')
        for trade in row['journal']:
            delta=trade['value']*(1 if trade['side'] in ('sell','cash_conversion') else -1)
            if not math.isclose(trade['cash_before']+delta,trade['cash_after'],abs_tol=1e-6) or not math.isclose(trade['units']*trade['adjusted_price'],trade['value'],abs_tol=1e-6):raise ValueError('Trade does not reconcile')


def main():
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--session');args=parser.parse_args()
    now=datetime.now(timezone.utc); expected=args.session or store.completed_session(now); results=[]
    if args.session:
        cal=store.calendar(int(expected[:4]))
        if not cal.is_session(expected) or cal.session_close(expected).to_pydatetime()>now:
            raise ValueError('Explicit session has not closed')
    for key,builder in [('funds',fund_snapshot),('january',january_snapshot)]:
        store.attempt(key,'running',expected,now)
        try:
            payload,meta=builder(expected,now)
            store.publish(key,payload,meta)
            store.attempt(key,'succeeded',expected,now)
            results.append({'study':key,'status':'succeeded','data_through':expected})
        except Exception:
            store.attempt(key,'blocked',expected,now)
            results.append({'study':key,'status':'blocked','reason':'Source coverage or account reconciliation incomplete; prior evidence retained'})
    print(json.dumps(results))
    summary=os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary,'a') as f:
            f.write('## Strategy research refresh\n\n'+ '\n'.join(f"- {r['study']}: **{r['status']}** (expected {expected})" for r in results)+'\n')
    if any(r['status']!='succeeded' for r in results):raise SystemExit(1)


if __name__=='__main__':main()
