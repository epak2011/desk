"""Reconstruct current deployed recommendations; no automatic PM conventions invented."""
import sys,json,gzip,hashlib,time,pickle
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor,as_completed
from datetime import datetime,timezone
import numpy as np,pandas as pd
R=Path(__file__).resolve().parents[2];W=R/'work';O=R/'outputs/app-historical-fidelity';D=W/'extended-rule-replay-2000-2026'
sys.path[:0]=[str(W/'trading-desk'),str(W/'current-rule-replay-2026-11-08/frozen')]
import tactical,decision_contract,validation_backtest as adapter,validation_engine as base,research_fast_levels
from research_array_prefix import Prepared
from research_fast_recent_lows import recent_local_lows
ORIGINALS=(tactical.detect_key_levels,tactical._recent_local_lows,tactical.shadow_entry_confirmation)
KEYS=['action','entry_size','entry','stop','t1','t2','trigger','trigger_fired','trigger_fired_reason','ma20','ma50','ma100','ma200','rsi14','rs','rs_delta','tech_delta','setup_score','market_regime','state','reward_risk','atr_pct','extension_warning','extension_overlay_applied','entry_trigger_fired','entry_level_held','ma50_history']
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,x):
 p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(x,separators=(',',':'),allow_nan=False,default=str));tmp.replace(p)
def identity():
 paths=[Path(__file__),O/'protocol.md',W/'trading-desk/tactical.py',W/'trading-desk/worker.py',W/'trading-desk/decision_contract.py',W/'trading-desk/public_contract.py',W/'trading-desk/position_policy.py',W/'trading-desk/position_management.py',W/'trading-desk/portfolio_context.py',W/'trading-desk/api_repository.py',D/'manifest.json',W/'trading-desk/research_fast_levels.py',W/'current-rule-replay-2026-11-08/frozen/research_fast_recent_lows.py',W/'current-rule-replay-2026-11-08/frozen/research_array_prefix.py',W/'current-rule-replay-2026-11-08/frozen/research_array_frames.py']
 return {str(p.relative_to(R)):sha(p) for p in paths}
def run(ticker,ident):
 dst=O/'stocks'/f'{ticker}.json';tape=O/'tapes'/f'{ticker}.jsonl.gz'
 if dst.exists():
  old=json.loads(dst.read_text());assert old['identity']==ident
  if old['status']=='included':assert tape.exists() and sha(tape)==old['tape_sha256']
  return {'ticker':ticker,'status':old['status'],'cached':True}
 report=json.loads((R/'outputs/extended-current-rules-comparison/stocks'/f'{ticker}.json').read_text())
 if report.get('unavailable'):
  save(dst,dict(ticker=ticker,identity=ident,status='excluded',reason=report['unavailable']));return {'ticker':ticker,'status':'excluded'}
 manifest=json.loads((D/'manifest.json').read_text())['files'];source=D/'provider'/f'{ticker}.csv';assert sha(source)==manifest[ticker]['sha256']
 raw=adapter.load_provider(source);n,a=adapter.prepare_frame(raw);bn,ba=adapter.prepare_frame(adapter.load_provider(D/'provider/SPY.csv'));ps,pb=Prepared(n,a),Prepared(bn,ba)
 cal=bn.index;days=[d for d in cal if pd.Timestamp('2021-01-04')<=d<=pd.Timestamp('2026-11-05') and d in n.index and n.index.get_loc(d)>=201]
 if not days:
  save(dst,dict(ticker=ticker,identity=ident,status='excluded',reason='No warmed eligible close'));return {'ticker':ticker,'status':'excluded'}
 seed=cal[cal.get_loc(days[0])-1];ds=[seed]+days;assert all(d in n.index for d in ds)
 oldcache=D/'signal-cache'/(base.digest({'ticker':ticker,'identity':report['identity'],'inputs':manifest[ticker]['sha256']})+'.pickle');previous=pickle.loads(oldcache.read_bytes())
 diffs=[];counts={};sizes={};nullsize=0;probes=[];fields={};start=time.time()
 tactical.detect_key_levels=research_fast_levels.detect_key_levels;tactical._recent_local_lows=recent_local_lows
 shadow=ORIGINALS[2]
 # As-of clock is passed only to the existing shadow audit function; action rules untouched.
 tmp=tape.with_suffix('.tmp')
 with gzip.open(tmp,'wt',encoding='utf8',compresslevel=5) as f:
  for i,dt in enumerate(ds):
   d=str(dt.date());cut=dt-pd.DateOffset(years=2);sh=ps.window(dt,cut);bh=pb.window(dt,cut)
   tactical.shadow_entry_confirmation=lambda h,t,tr,as_of=None:shadow(h,t,tr,as_of=dt)
   state=tactical.apply_extension_execution_overlay(tactical.compute(sh,bh));assert state and state.get('action')
   if i in {0,len(ds)//2,len(ds)-1}:
    # Full original pandas/source equality, including historical context, not just action.
    tactical.detect_key_levels=ORIGINALS[0];tactical._recent_local_lows=ORIGINALS[1]
    slow=tactical.apply_extension_execution_overlay(tactical.compute(adapter.historical_prefix(n,a,dt).loc[cut:],adapter.historical_prefix(bn,ba,dt).loc[cut:]))
    tactical.detect_key_levels=research_fast_levels.detect_key_levels;tactical._recent_local_lows=recent_local_lows
    assert json.dumps(state,sort_keys=True,default=str)==json.dumps(slow,sort_keys=True,default=str),(ticker,d,'full-state acceleration mismatch')
    probes.append(d)
   captured=d+'T23:00:00+00:00';receipt=decision_contract.build_decision_receipt(ticker,state,engine_version='rules-2026.08-d',captured_at=captured)
   record={'ticker':ticker,'session':d,'hypothetical_receipt':True,'state':state,'receipt':receipt}
   f.write(json.dumps(record,separators=(',',':'),default=str,allow_nan=False)+'\n')
   counts[state['action']]=counts.get(state['action'],0)+1;size=str(state.get('entry_size'));sizes[size]=sizes.get(size,0)+1
   if state['action'] in ['enter','enter_now','accumulate'] and not state.get('entry_size'):nullsize+=1
   old=previous.get(d)
   if old:
    changed=[k for k in ['action','entry_size','stop','rs_delta','tech_delta'] if old.get(k)!=state.get(k)]
    if changed:diffs.append({'session':d,'fields':changed,'previous_action':old['action'],'deployed_action':state['action'],'previous_size':old.get('entry_size'),'deployed_size':state.get('entry_size'),'previous_stop':old.get('stop'),'deployed_stop':state.get('stop')})
   for k in KEYS:
    if state.get(k) is not None:fields[k]=fields.get(k,0)+1
 tmp.replace(tape)
 save(dst,dict(ticker=ticker,status='included',identity=ident,source_sha256=sha(source),tape_sha256=sha(tape),sessions=len(ds),first=str(ds[0].date()),last=str(ds[-1].date()),action_counts=counts,entry_size_counts=sizes,actionable_missing_entry_size=nullsize,available_fields=fields,original_source_full_state_checks=probes,prior_research_differences=diffs,elapsed_seconds=round(time.time()-start,2)))
 return dict(ticker=ticker,status='included',sessions=len(ds),seconds=round(time.time()-start))
def main():
 for d in ['stocks','tapes']:(O/d).mkdir(parents=True,exist_ok=True)
 ident=identity();save(O/'frozen-identity.json',ident);names=sorted(p.stem for p in (R/'outputs/extended-current-rules-comparison/stocks').glob('*.json'));assert len(names)==504
 start=time.time()
 with ProcessPoolExecutor(max_workers=4) as pool:
  for i,f in enumerate(as_completed([pool.submit(run,t,ident) for t in names]),1):
   row=f.result();print(i,len(names),row,round(time.time()-start),flush=True);save(O/'progress.json',dict(resolved=i,requested=len(names),elapsed_seconds=round(time.time()-start),latest=row))
if __name__=='__main__':main()
