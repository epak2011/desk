"""Full archived current-app replay. Offline; no model, DB, email or trade access."""
from __future__ import annotations
import argparse, gzip, hashlib, json, math, sys, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(Path(__file__).parent)]
import live_rules, missing_history, date_aligned_rs, tactical
import validation_backtest as adapter
from ledger import new_book, receipt, plan, advance, plan_full_technical
from report import nyse_partial_year
MODES=["APP_FIXED","UNAMBIGUOUS_CONTROL","ENTRY_HOLD","TECHNICAL_FULL"]
POLICY="audited-app-fixed-zero-cash-v1"
START=pd.Timestamp("2021-01-04");END=pd.Timestamp("2026-11-05")

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
INPUT_HASH_FIELDS=('source_sha256','spy_sha256','qqq_sha256','source_manifest_sha256')
def verified_input_hashes(ticker,data,qqq_path):
    data=Path(data);qqq_path=Path(qqq_path)
    manifest_path=data/'manifest.json'
    manifest=json.loads(manifest_path.read_text())['files']
    source=data/'provider'/(ticker+'.csv')
    spy=data/'provider'/'SPY.csv'
    if not source.exists():raise ValueError('Missing archived provider file')
    if ticker not in manifest or 'SPY' not in manifest:raise ValueError('Provider hash mismatch')
    hashes={'source_sha256':sha(source),'spy_sha256':sha(spy),'qqq_sha256':sha(qqq_path),'source_manifest_sha256':sha(manifest_path)}
    if hashes['source_sha256']!=manifest[ticker]['sha256']:raise ValueError('Provider hash mismatch')
    if hashes['spy_sha256']!=manifest['SPY']['sha256']:raise ValueError('Benchmark provider checksum mismatch')
    return hashes
def cached_inputs_match(old,identity,hashes):
    return old.get('identity')==identity and all(old.get(field)==hashes[field] for field in INPUT_HASH_FIELDS)
def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp')
    text=json.dumps(value,separators=(',',':'),allow_nan=False,default=str)
    if path.suffix=='.gz':temp.write_bytes(gzip.compress(text.encode(),mtime=0))
    else:temp.write_text(text+'\n')
    temp.replace(path)

def equal(a,b):
    if isinstance(a,dict) and isinstance(b,dict):return a.keys()==b.keys() and all(equal(a[k],b[k]) for k in a)
    if isinstance(a,(list,tuple)) and isinstance(b,(list,tuple)):return len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
    if isinstance(a,(int,float,np.number)) and isinstance(b,(int,float,np.number)) and not isinstance(a,bool) and not isinstance(b,bool):return math.isclose(float(a),float(b),rel_tol=1e-11,abs_tol=1e-10)
    return a==b

def native(stock,bench,day):
    original=tactical.shadow_entry_confirmation
    tactical.shadow_entry_confirmation=lambda h,t,tr,as_of=None:original(h,t,tr,as_of=day)
    try:return live_rules.compute(stock,bench)
    finally:tactical.shadow_entry_confirmation=original

def hold_curve(frame,capital):
    q=capital/float(frame.Open.iloc[0]);cash=100000.-capital;values=[]
    for i,(_,bar) in enumerate(frame.iterrows()):
        if i:q*=float(bar['Stock Splits']) or 1.;cash+=q*float(bar.Dividends)
        values.append(cash+q*float(bar.Close))
    # Independent vector calculation, including splits and cash dividends.
    splits=frame['Stock Splits'].replace(0.,1.).to_numpy().copy();splits[0]=1.
    units=capital/float(frame.Open.iloc[0])*np.cumprod(splits)
    div=units*frame.Dividends.to_numpy();div[0]=0.
    check=100000.-capital+np.cumsum(div)+units*frame.Close.to_numpy()
    if not np.allclose(values,check,rtol=1e-12,atol=2e-6):raise ValueError('Independent holding account mismatch')
    return values

def worker(task):
    ticker,data,prior,out,qqq_path,identity=task;data,prior,out=map(Path,(data,prior,out));target=out/'stocks'/(ticker+'.json.gz')
    if target.exists():
        old=json.loads(gzip.decompress(target.read_bytes()))
        try:hashes=verified_input_hashes(ticker,data,qqq_path)
        except Exception as exc:
            return {'ticker':ticker,'status':'failed','reason':str(exc),'cached':False}
        if not cached_inputs_match(old,identity,hashes):
            return {'ticker':ticker,'status':'failed','reason':'Cached result input hash mismatch','cached':False}
        return {'ticker':ticker,'status':old['status'],'cached':True}
    phase="input_coverage"
    input_hashes=None
    try:
        input_hashes=verified_input_hashes(ticker,data,qqq_path)
        source=data/'provider'/(ticker+'.csv')
        manifest=json.loads((data/'manifest.json').read_text())['files']
        nominal,adjusted=adapter.prepare_frame(adapter.load_provider(source))
        bn,ba=adapter.prepare_frame(adapter.load_provider(data/'provider/SPY.csv'))
        qn,qa=adapter.prepare_frame(adapter.load_provider(qqq_path))
        cal=bn.index;sample=cal[(cal>=START)&(cal<=END)]
        candidates=[d for d in sample if d in nominal.index and cal.get_loc(d)>0 and cal[cal.get_loc(d)-1] in nominal.index]
        if not candidates:raise ValueError('No sample session with a prior stock/benchmark seed')
        start=candidates[0];dates=sample[sample>=start];seed=cal[cal.get_loc(start)-1]
        if not dates.isin(nominal.index).all():raise ValueError('Missing stock sessions inside declared account window')
        dates_with_seed=[seed]+list(dates)
        phase='rule_reconstruction'
        old_report_path=prior/'stocks-app50'/(ticker+'.json');old_states={};tape_hash=None
        if old_report_path.exists():
            old_report=json.loads(old_report_path.read_text())
            if old_report.get('status')=='included':
                if old_report.get('source_sha256')!=sha(source):raise ValueError('Old state provider vintage mismatch')
                old_hash=old_report['identity']['work/trading-desk/tactical.py']
                if old_hash!=sha(ROOT/'tactical.py'):raise ValueError('Legacy core is not byte-identical')
                if old_report['identity'].get('work/trading-desk/decision_contract.py')!=sha(ROOT/'decision_contract.py'):raise ValueError('Legacy receipt contract is not byte-identical')
                tape=prior/'tapes-app50'/(ticker+'.jsonl.gz');tape_hash=sha(tape)
                if tape_hash!=old_report['tape_sha256']:raise ValueError('Old state tape checksum mismatch')
                with gzip.open(tape,'rt') as stream:old_states={r['session']:r['state'] for r in map(json.loads,stream)}
        checkpoints={seed,dates[0],dates[len(dates)//2],dates[-1]}
        for year in range(2021,2027):
            in_year=dates[dates.year==year]
            if len(in_year):checkpoints.add(in_year[-1])
        checks=[];reused=0;recomputed=0;action_changes=0;records=[]
        for day in dates_with_seed:
            stamp=str(day.date());cut=day-pd.DateOffset(years=2)
            # The historic input prefix is expressed in that close's share units.
            s=adapter.historical_prefix(nominal,adjusted,day).loc[cut:]
            b=adapter.historical_prefix(bn,ba,day).loc[cut:]
            old=old_states.get(stamp)
            reusable=old is not None and len(s)>=200 and s.index.equals(b.index)
            if reusable:
                state={**old,'history':missing_history.describe(s),'rs_alignment_version':date_aligned_rs.VERSION};reused+=1
                if day in checkpoints:
                    check=native(s,b,day)
                    if not equal(state,check):
                        differing=[k for k in set(state)|set(check or {}) if not equal(state.get(k),(check or {}).get(k))]
                        raise ValueError('Certified-cache source mismatch '+stamp+': '+','.join(differing))
                    checks.append(stamp)
            else:state=native(s,b,day);recomputed+=1
            if not state:raise ValueError('Current pipeline cannot issue a state at '+stamp)
            if old and state['action']!=old['action']:action_changes+=1
            records.append((stamp,state,receipt(ticker,state,stamp)))
        sample_nominal=nominal.loc[dates];controls={}
        for symbol,frame in [('STOCK',sample_nominal),('SPY',bn.loc[dates]),('QQQ',qn.loc[dates])]:
            controls['HOLD_'+symbol+'_25']=hold_curve(frame,25000.)
            controls['HOLD_'+symbol+'_100']=hold_curve(frame,100000.)
        books={m:new_book() for m in MODES};curves={m:[] for m in MODES};traces={m:[] for m in MODES}
        stamp,state,rec=records[0]
        for mode in MODES:
            books[mode]=plan_full_technical(books[mode],state,rec,stamp) if mode=='TECHNICAL_FULL' else plan(books[mode],ticker,state,rec,stamp,mode)[0]
        for stamp,state,rec in records[1:]:
            v=nominal.loc[stamp];bar=(float(v.Open),float(v.Close),float(v['Stock Splits']) or 1.,float(v.Dividends))
            for mode in MODES:
                p=advance(books[mode],bar,stamp,1.,1.);curves[mode].append(p['equity'])
                traces[mode].append({'cash':p['cash'],'shares':p['shares'],'stop':p['stop'],'average_entry':p['average_entry']})
                books[mode]=plan_full_technical(p,state,rec,stamp) if mode=='TECHNICAL_FULL' else plan(p,ticker,state,rec,stamp,mode)[0]
        curves.update(controls)
        rows=[];annual=[]
        for mode,values in curves.items():
            arr=np.r_[100000.,values];dd=float((arr/np.maximum.accumulate(arr)-1).min()*100)
            full=mode=='TECHNICAL_FULL' or mode.endswith('_100');suffix='_100' if full else '_25'
            row={'ticker':ticker,'mode':mode,'start':str(start.date()),'end':str(dates[-1].date()),'common_2021_start':start==START,'final_value':values[-1],'return_pct':(values[-1]/100000.-1)*100,'max_drawdown_pct':dd,'same_stock_final_value':controls['HOLD_STOCK'+suffix][-1],'spy_final_value':controls['HOLD_SPY'+suffix][-1],'qqq_final_value':controls['HOLD_QQQ'+suffix][-1],'same_stock_gap_dollars':values[-1]-controls['HOLD_STOCK'+suffix][-1],'spy_gap_dollars':values[-1]-controls['HOLD_SPY'+suffix][-1],'qqq_gap_dollars':values[-1]-controls['HOLD_QQQ'+suffix][-1]}
            rows.append(row)
            for year in range(2021,2027):
                ix=np.where(dates.year==year)[0]
                if not len(ix):continue
                lo,hi=int(ix[0]),int(ix[-1]);before=values[lo-1] if lo else 100000.
                annual.append({'ticker':ticker,'mode':mode,'year':year,'start':str(dates[lo].date()),'end':str(dates[hi].date()),'partial_year':nyse_partial_year(dates[lo],dates[hi]), 'return_pct':(values[hi]/before-1)*100})
        result={'identity':identity,'ticker':ticker,'status':'included','policy':POLICY,'paper_interpretation_not_actual_fills':True,'source_sha256':input_hashes['source_sha256'],'spy_sha256':input_hashes['spy_sha256'],'qqq_sha256':input_hashes['qqq_sha256'],'source_manifest_sha256':input_hashes['source_manifest_sha256'],'prior_tape_sha256':tape_hash,'start':str(start.date()),'end':str(dates[-1].date()),'sessions':len(dates),'common_2021_start':start==START,'source_checks':checks,'reused_calls':reused,'recomputed_calls':recomputed,'action_changes_from_prior_tape':action_changes,'rows':rows,'annual':annual,'dates':[str(d.date()) for d in dates],'curves':curves,'traces':traces,'fills':{m:books[m]['fills'] for m in MODES},'raises':{m:books[m]['raises'] for m in MODES},'cancels':{m:books[m]['cancels'] for m in MODES},'pending_final_close':{m:books[m]['pending'] for m in MODES}}
    except Exception as exc:
        # Numerical/coverage failures are quarantined, not converted into returns.
        result={'identity':identity,'ticker':ticker,'status':'excluded' if phase=='input_coverage' and 'hash mismatch' not in str(exc) else 'failed','phase':phase,'reason':str(exc)}
        if input_hashes:result.update(input_hashes)
    write(target,result)
    return {'ticker':ticker,'status':result['status'],'reason':result.get('reason'),'sessions':result.get('sessions')}

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,required=True);p.add_argument('--prior',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--qqq',type=Path,required=True);p.add_argument('--tickers');p.add_argument('--workers',type=int,choices=range(1,5),default=4);a=p.parse_args()
    paths=[ROOT/'tactical.py',ROOT/'live_rules.py',ROOT/'date_aligned_rs.py',ROOT/'missing_history.py',ROOT/'decision_contract.py',ROOT/'portfolio_context.py',ROOT/'position_management.py',ROOT/'position_policy.py',ROOT/'validation_backtest.py',ROOT/'research/audited-app-replay-v1/protocol.md',Path(__file__),Path(__file__).with_name('ledger.py'),Path(__file__).with_name('report.py')]
    identity={str(x.relative_to(ROOT)):sha(x) for x in paths}
    identity['matched_qqq_provider_sha256']=sha(a.qqq)
    provider_manifest=json.loads((a.data/'manifest.json').read_text())['files']
    if sha(a.data/'provider/SPY.csv')!=provider_manifest['SPY']['sha256']:raise ValueError('Benchmark provider checksum mismatch')
    benchmark,_=adapter.prepare_frame(adapter.load_provider(a.qqq))
    expected=adapter.load_provider(a.data/'provider/SPY.csv').loc[START:END].index
    if not expected.isin(benchmark.index).all():raise ValueError('QQQ does not cover all declared sample sessions')
    names=sorted(p.stem for p in (a.prior/'stocks-app50').glob('*.json')) if not a.tickers else a.tickers.split(',')
    manifest={'study':POLICY,'engine_version':live_rules.VERSION,'production_revision':'a923eb5d9fb5d07e1435c4eb63113728e73ea478','start':str(START.date()),'end':str(END.date()),'requested':names,'source_identity':identity,'source_manifest_sha256':sha(a.data/'manifest.json'),'qqq_provider':{'path':str(a.qqq),'sha256':sha(a.qqq),'note':'Separately archived provider OHLCV/corporate-action file, cropped to the identical account dates'},'zero_added_costs':True,'cash_yield':0.,'initial_account':100000.,'max_app_stock_sleeve':25000.,'cache_policy':'Identity-only date alignment; hash-verified source and deterministic current-source checkpoints; all other states recomputed','status':'running'}
    dest=a.out/'manifest.json'
    if dest.exists():
        previous=json.loads(dest.read_text())
        if previous.get('source_identity')!=identity or previous.get('requested')!=names or previous.get('source_manifest_sha256')!=manifest['source_manifest_sha256'] or previous.get('qqq_provider',{}).get('sha256')!=manifest['qqq_provider']['sha256']:
            raise ValueError('Resumed manifest does not match current inputs')
    write(dest,manifest);started=time.time();done=[]
    with ProcessPoolExecutor(max_workers=a.workers) as pool:
        tasks=[(n,str(a.data),str(a.prior),str(a.out),str(a.qqq),identity) for n in names]
        for f in as_completed([pool.submit(worker,t) for t in tasks]):
            row=f.result();done.append(row);write(a.out/'progress.json',{'resolved':len(done),'requested':len(names),'elapsed_seconds':round(time.time()-started),'latest':row});print(len(done),len(names),row,round(time.time()-started),flush=True)
    manifest['status']='failed' if any(r['status']=='failed' for r in done) else 'complete';manifest['resolved']=len(done);manifest['included']=sum(r['status']=='included' for r in done);manifest['excluded']=sum(r['status']=='excluded' for r in done);write(dest,manifest)
    if manifest['status']=='failed':raise SystemExit('Replay failed; no results may be accepted')
    from report import build
    print(json.dumps(build(a.out)),flush=True)

if __name__=='__main__':main()
