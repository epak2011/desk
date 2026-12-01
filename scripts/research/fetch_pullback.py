from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import yfinance as yf
out=Path('outputs/index-pullback-study/provider');out.mkdir(parents=True,exist_ok=True)
def fetch(ticker):
 f=yf.Ticker(ticker).history(start='1998-01-01',end='2026-01-01',auto_adjust=False,actions=True,repair=False,raise_errors=True,timeout=30)
 assert not f.empty
 f.index=f.index.tz_localize(None).normalize();f.index.name='Date';f.to_csv(out/f'{ticker}.csv')
 return ticker,len(f),str(f.index[0].date()),str(f.index[-1].date())
with ThreadPoolExecutor(max_workers=2) as pool:print(list(pool.map(fetch,['SPY','QQQ'])))
