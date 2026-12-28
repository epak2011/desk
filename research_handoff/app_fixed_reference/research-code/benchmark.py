import sys,time,json,importlib.util
from pathlib import Path
import pandas as pd
R=Path(__file__).resolve().parents[2];W=R/'work';sys.path[:0]=[str(W/'trading-desk'),str(W/'current-rule-replay-2026-11-08/frozen')]
import tactical,validation_backtest as adapter,research_fast_levels
from research_array_prefix import Prepared
from research_fast_recent_lows import recent_local_lows
raw=adapter.load_provider(W/'extended-rule-replay-2000-2026/provider/AAPL.csv');n,a=adapter.prepare_frame(raw)
bn,ba=adapter.prepare_frame(adapter.load_provider(W/'extended-rule-replay-2000-2026/provider/SPY.csv'));ps=Prepared(n,a);pb=Prepared(bn,ba)
oldhist=tactical.ma_test_history;oldlevels=tactical.detect_key_levels;oldlows=tactical._recent_local_lows
dates=[str(d.date()) for d in n.loc['2021-01-04':'2021-01-18'].index];out=[]
for fast in [False,True]:
 tactical.detect_key_levels=research_fast_levels.detect_key_levels if fast else oldlevels
 tactical._recent_local_lows=recent_local_lows if fast else oldlows
 start=time.time();records=[]
 for d in dates:
  dt=pd.Timestamp(d);cut=dt-pd.DateOffset(years=2)
  if fast:
   sh=ps.window(dt,cut);bh=pb.window(dt,cut)
  else:sh=adapter.historical_prefix(n,a,dt).loc[cut:];bh=adapter.historical_prefix(bn,ba,dt).loc[cut:]
  x=tactical.apply_extension_execution_overlay(tactical.compute(sh,bh));records.append(x)
 out.append({'fast':fast,'seconds':time.time()-start,'records':records})
for a,b in zip(out[0]['records'],out[1]['records']):assert json.dumps(a,sort_keys=True,default=str)==json.dumps(b,sort_keys=True,default=str)
print(json.dumps([{k:v for k,v in r.items() if k!='records'} for r in out]))
