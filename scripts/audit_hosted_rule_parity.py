"""Offline, archived-input engine impact census; no downloads, model calls or DB writes."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import pandas as pd
import current_rules_replay
import live_rules
import tactical

DATES=["2021-12-31","2022-12-30","2023-12-29","2024-12-31","2025-12-31","2026-11-05"]

def read(path):
    frame=pd.read_csv(path,parse_dates=["Date"]).set_index("Date").sort_index()
    if "Adj Close" in frame:
        factor=frame["Adj Close"]/frame["Close"]
        frame[["Open","High","Low","Close"]]=frame[["Open","High","Low","Close"]].mul(factor,axis=0)
    return frame[["Open","High","Low","Close","Volume"]].dropna()


def inspect(args):
    path,bench_path=args
    stock,bench=read(path),read(bench_path)
    rows=[]
    for wanted in DATES:
        sessions=bench.loc[:wanted].index
        if not len(sessions):continue
        end=sessions[-1];start=end-pd.DateOffset(years=2)
        full=stock.loc[:end];bfull=bench.loc[:end]
        if full.empty or full.index[-1]!=end:
            rows.append({"ticker":path.stem,"date":str(end.date()),"status":"missing_stock_session"});continue
        short=full.loc[start:];bshort=bfull.loc[start:]
        legacy=tactical.compute(short,bshort)
        legacy=tactical.apply_extension_execution_overlay(legacy) if legacy else None
        current=current_rules_replay.compute(full,bfull)
        hosted=live_rules.compute(short,bshort)
        parity=current==hosted
        rows.append({"ticker":path.stem,"date":str(end.date()),"status":"compared","bars":len(short),
                     "technical_call_parity":parity,"legacy_action":(legacy or {}).get("action"),
                     "current_action":(current or {}).get("action"),
                     "action_changed":(legacy or {}).get("action")!=(current or {}).get("action"),
                     "legacy_rs_delta":(legacy or {}).get("rs_delta"),"current_rs_delta":(current or {}).get("rs_delta")})
    return rows


def main():
    p=argparse.ArgumentParser();p.add_argument("--data",type=Path,required=True);p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    if a.output.exists():raise ValueError("Choose a new evidence path")
    files=sorted(x for x in a.data.glob("*.csv") if x.stem not in {"SPY","QQQ","SGOV"})
    source_names=["scripts/audit_hosted_rule_parity.py","live_rules.py","current_rules_replay.py","missing_history.py","date_aligned_rs.py","tactical.py"]
    source_hashes={n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in source_names}
    rows=[]
    with ProcessPoolExecutor(max_workers=4) as pool:
        for i,result in enumerate(pool.map(inspect,[(x,a.data/"SPY.csv") for x in files])):
            rows.extend(result)
            if (i+1)%100==0:print(f"Audited {i+1}/{len(files)} archived symbols",flush=True)
    checked=[r for r in rows if r["status"]=="compared"]
    report={"study":"hosted-rule-technical-parity-audit-v1","engine_version":live_rules.VERSION,
            "scope":"Archived survivor-universe boundary census, not a performance backtest or point-in-time constituent universe",
            "dates":DATES,"symbols":len(files),"compared":len(checked),"unavailable":len(rows)-len(checked),
            "parity_mismatches":sum(not r["technical_call_parity"] for r in checked),
            "action_changes":sum(r["action_changed"] for r in checked),
            "input_sha256":{x.name:hashlib.sha256(x.read_bytes()).hexdigest() for x in files+[a.data/"SPY.csv"]},
            "source_sha256":source_hashes,
            "limitations":["No historical AI or source-availability reconstruction","Calls at selected dates, not full daily paths or return comparisons","Missing sessions explicitly counted","Archived studies remain unchanged"],"rows":rows}
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps({k:report[k] for k in ["symbols","compared","unavailable","parity_mismatches","action_changes"]}),flush=True)
    if report["parity_mismatches"]:raise SystemExit(1)

if __name__=="__main__":main()
