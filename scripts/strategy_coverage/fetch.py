"""Free observed 2026 sources, kept separate from frozen completed-year studies."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import requests, yfinance as yf, hashlib, json
ROOT=Path(__file__).resolve().parents[5];OUT=ROOT/'outputs/strategy-2026-coverage';PROVIDER=OUT/'provider';SOURCE=OUT/'sources'
PROVIDER.mkdir(parents=True,exist_ok=True);SOURCE.mkdir(exist_ok=True)
END='2026-12-14' # exclusive: latest completed session is December 11
TICKERS=['SPY','QQQ','TQQQ','SPXL','EFA','IEF','VNQ','DBC','AGG','XLB','XLE','XLF','XLI','XLK','XLP','XLU','XLV','XLY']
FILES=['10_Portfolios_Prior_12_2_CSV.zip','Portfolios_Formed_on_BE-ME_CSV.zip','Portfolios_Formed_on_OP_CSV.zip','Portfolios_Formed_on_INV_CSV.zip','6_Portfolios_2x3_CSV.zip','F-F_Research_Data_Factors_CSV.zip']
SOURCES={n:'https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/'+n for n in FILES}
for n in ['Quality-Minus-Junk-10-QualitySorted-Portfolios-Monthly.xlsx','Quality-Minus-Junk-Factors-Monthly.xlsx']:SOURCES[n]='https://www.aqr.com/-/media/AQR/Documents/Insights/Data-Sets/'+n

def fund(t):
 p=PROVIDER/f'{t}.csv'
 if not p.exists():
  d=yf.Ticker(t).history(start='2010-01-01',end=END,auto_adjust=False,actions=True,repair=False,raise_errors=True,timeout=45)
  assert not d.empty;t0=d.index[-1].date();assert str(t0)<END
  d.index=d.index.tz_localize(None).normalize();d.index.name='Date';d.to_csv(p)
 return dict(file=str(p.relative_to(OUT)),source=f'https://finance.yahoo.com/quote/{t}/history/',sha256=hashlib.sha256(p.read_bytes()).hexdigest())
def author(item):
 n,url=item;p=SOURCE/n
 try:
  r=requests.get(url,timeout=60,headers={'User-Agent':'TradingDeskResearch/1.0'});r.raise_for_status();p.write_bytes(r.content)
  return dict(file=str(p.relative_to(OUT)),source=url,sha256=hashlib.sha256(r.content).hexdigest())
 except Exception as e:return dict(file=str(p.relative_to(OUT)),source=url,error=str(e))
if __name__=='__main__':
 with ThreadPoolExecutor(max_workers=4) as pool:manifest=list(pool.map(fund,TICKERS))+list(pool.map(author,SOURCES.items()))
 (OUT/'source-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n');print(json.dumps(manifest,indent=2))
