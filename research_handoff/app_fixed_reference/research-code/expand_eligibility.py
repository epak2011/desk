"""Expand immutable source tapes to the deployed50-bar eligibility, not a new strategy."""
import sys,json,gzip,hashlib,os,time
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor,as_completed
import pandas as pd
R=Path(__file__).resolve().parents[2];W=R/'work';O=R/'outputs/app-historical-fidelity';D=W/'extended-rule-replay-2000-2026'
sys.path[:0]=[str(W/'trading-desk'),str(W/'current-rule-replay-2026-11-08/frozen')]
import tactical,decision_contract,validation_backtest as adapter,research_fast_levels
from research_array_prefix import Prepared
from research_fast_recent_lows import recent_local_lows
ORIG=(tactical.detect_key_levels,tactical._recent_local_lows,tactical.shadow_entry_confirmation)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,x):
 t=p.with_suffix('.tmp');t.write_text(json.dumps(x,separators=(',',':'),allow_nan=False,default=str));t.replace(p)
def expand(t):
 old=json.loads((O/'stocks'/f'{t}.json').read_text());dst=O/'stocks-app50'/f'{t}.json';target=O/'tapes-app50'/f'{t}.jsonl.gz'
 ident={str(p.relative_to(R)):sha(p) for p in [Path(__file__),O/'app-eligibility-amendment.md',O/'stocks'/f'{t}.json',O/'frozen-identity.json']}
 if dst.exists():r=json.loads(dst.read_text());assert r['coverage_identity']==ident;return {'ticker':t,'added':r.get('added_early_sessions',0),'cached':True}
 if old['status']=='excluded' and t not in ['FDXF','HONA']:
  save(dst,{**old,'coverage_identity':ident,'added_early_sessions':0});return {'ticker':t,'excluded':old['reason']}
 src=D/'provider'/f'{t}.csv';raw=adapter.load_provider(src);n,a=adapter.prepare_frame(raw);bn,ba=adapter.prepare_frame(adapter.load_provider(D/'provider/SPY.csv'));cal=bn.index
 firsts=[d for d in cal if pd.Timestamp('2020-12-31')<=d<=pd.Timestamp('2026-11-05') and d in n.index and n.index.get_loc(d)>=49]
 if not firsts:
  save(dst,{**old,'status':'excluded','reason':'No source50-observation signal','coverage_identity':ident,'added_early_sessions':0});return {'ticker':t,'excluded':'source50warmup'}
 first=firsts[0];expected=cal[(cal>=first)&(cal<=pd.Timestamp('2026-11-05'))]
 assert all(d in n.index for d in expected),(t,'missing calendar coverage after first app50signal')
 oldfirst=pd.Timestamp(old['first']) if old['status']=='included' else pd.Timestamp('2026-11-06');extra=[d for d in expected if d<oldfirst]
 report={**old,'coverage_identity':ident,'added_early_sessions':len(extra),'status':'included','source_sha256':sha(src),'first':str(first.date()),'last':str(expected[-1].date()),'sessions':len(expected)}
 if not extra:
  if target.exists():target.unlink()
  os.link(O/'tapes'/f'{t}.jsonl.gz',target);save(dst,report);return {'ticker':t,'added':0}
 ps,pb=Prepared(n,a),Prepared(bn,ba);tactical.detect_key_levels=research_fast_levels.detect_key_levels;tactical._recent_local_lows=recent_local_lows
 counts=dict(old.get('action_counts',{}));sizes=dict(old.get('entry_size_counts',{}));missing=old.get('actionable_missing_entry_size',0);probes=list(old.get('original_source_full_state_checks',[]));shadow=ORIG[2]
 tmp=target.with_suffix('.tmp')
 with gzip.open(tmp,'wt',encoding='utf8',compresslevel=5) as f:
  for i,dt in enumerate(extra):
   d=str(dt.date());cut=dt-pd.DateOffset(years=2);tactical.shadow_entry_confirmation=lambda h,tr,tf,as_of=None:shadow(h,tr,tf,as_of=dt)
   state=tactical.apply_extension_execution_overlay(tactical.compute(ps.window(dt,cut),pb.window(dt,cut)));assert state and state.get('action')
   if i in [0,len(extra)-1]:
    tactical.detect_key_levels=ORIG[0];tactical._recent_local_lows=ORIG[1]
    slow=tactical.apply_extension_execution_overlay(tactical.compute(adapter.historical_prefix(n,a,dt).loc[cut:],adapter.historical_prefix(bn,ba,dt).loc[cut:]))
    tactical.detect_key_levels=research_fast_levels.detect_key_levels;tactical._recent_local_lows=recent_local_lows
    assert json.dumps(state,sort_keys=True,default=str)==json.dumps(slow,sort_keys=True,default=str),(t,d,'source50fullstate');probes.append(d)
   rec=decision_contract.build_decision_receipt(t,state,engine_version='rules-2026.08-d',captured_at=d+'T23:00:00+00:00')
   f.write(json.dumps({'ticker':t,'session':d,'hypothetical_receipt':True,'state':state,'receipt':rec},separators=(',',':'),default=str,allow_nan=False)+'\n')
   counts[state['action']]=counts.get(state['action'],0)+1;sz=str(state.get('entry_size'));sizes[sz]=sizes.get(sz,0)+1
   if state['action'] in ['enter','enter_now','accumulate'] and not state.get('entry_size'):missing+=1
  if old['status']=='included':
   with gzip.open(O/'tapes'/f'{t}.jsonl.gz','rt') as source:
    for line in source:f.write(line)
 tmp.replace(target);report.update(tape_sha256=sha(target),action_counts=counts,entry_size_counts=sizes,actionable_missing_entry_size=missing,original_source_full_state_checks=probes)
 save(dst,report);return {'ticker':t,'added':len(extra)}
def main():
 for d in ['stocks-app50','tapes-app50']:(O/d).mkdir(exist_ok=True)
 names=sorted(p.stem for p in (O/'stocks').glob('*.json'));assert len(names)==504
 with ProcessPoolExecutor(max_workers=4) as pool:
  for i,f in enumerate(as_completed([pool.submit(expand,t) for t in names]),1):print(i,len(names),f.result(),flush=True)
if __name__=='__main__':main()
