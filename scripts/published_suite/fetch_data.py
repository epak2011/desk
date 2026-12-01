from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import yfinance as yf
OUT=Path('outputs/published-strategy-suite/provider');OUT.mkdir(parents=True,exist_ok=True)
TICKERS=['SPY','QQQ','EFA','IEF','VNQ','DBC','AGG','XLB','XLE','XLF','XLI','XLK','XLP','XLU','XLV','XLY']
def fetch(ticker):
 f=yf.Ticker(ticker).history(start='1993-01-01',end='2026-01-01',auto_adjust=False,actions=True,repair=False,raise_errors=True,timeout=40)
 assert not f.empty and f[['Open','Close','Adj Close']].notna().all().all()
 f.index=f.index.tz_localize(None).normalize();f.index.name='Date';f.to_csv(OUT/f'{ticker}.csv')
 return ticker,len(f),str(f.index.min().date()),str(f.index.max().date())
if __name__=='__main__':
 with ThreadPoolExecutor(max_workers=2) as pool:
  for result in pool.map(fetch,TICKERS):print(result,flush=True)
