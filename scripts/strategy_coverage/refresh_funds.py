"""Refresh actual-ETF research through the last completed session, using free data.

Keep completed-year studies, stock archives and monthly author portfolios frozen.
Source files are immutable by digest; no trading rules or parameters are changed.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import gzip, hashlib, json, runpy, sys
from pathlib import Path

BACK = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(BACK))
import pandas as pd
import yfinance as yf
import market_briefing
import strategy_coverage

TICKERS = ['SPY','QQQ','TQQQ','SPXL','EFA','IEF','VNQ','DBC','AGG','XLB','XLE','XLF','XLI','XLK','XLP','XLU','XLV','XLY']


def main():
    now=datetime.now(timezone.utc)
    session=market_briefing.latest_completed_session(now)
    if session.year != 2026: raise ValueError('A new research-year package is required outside 2026.')
    destination=BACK/'research_artifacts'
    output=BACK.parents[2]/'outputs/strategy-2026-coverage'
    captured=output/'provider-refresh'
    captured.mkdir(parents=True,exist_ok=True)
    previous=strategy_coverage.snapshot()
    if session.isoformat() <= previous['latest_fund_session']:
        print(json.dumps({'status':'already_current','session':session.isoformat()})); return
    def fetch(ticker):
        frame=yf.Ticker(ticker).history(start='2010-01-01',end=(session+timedelta(days=1)).isoformat(),
            auto_adjust=False,actions=True,repair=False,raise_errors=True,timeout=45)
        if frame.empty: raise ValueError(f'{ticker}: empty history')
        frame.index=frame.index.tz_localize(None).normalize();frame.index.name='Date'
        if str(frame.index[-1].date()) != session.isoformat(): raise ValueError(f'{ticker}: completed-session coverage missing')
        if not frame.index.is_unique or not frame.index.is_monotonic_increasing: raise ValueError(f'{ticker}: invalid dates')
        raw=frame.to_csv().encode();digest=hashlib.sha256(raw).hexdigest()
        path=captured/f'{ticker}-{digest[:16]}.csv'
        if not path.exists(): path.write_bytes(raw)
        return ticker,frame,dict(file=str(path.relative_to(output)),sha256=digest,
            source=f'https://finance.yahoo.com/quote/{ticker}/history/',checked_at=now.isoformat(),
            observed_through=session.isoformat(),ticker=ticker)
    with ThreadPoolExecutor(max_workers=4) as pool: fetched=list(pool.map(fetch,TICKERS))
    frames={ticker:frame for ticker,frame,_ in fetched}
    sources=[source for _,_,source in fetched]
    helpers=runpy.run_path(str(BACK/'scripts/strategy_coverage/build.py'))
    row,group=helpers['row'],helpers['group']
    cutoff=session.isoformat()
    price_frame=pd.DataFrame({t:frames[t]['Adj Close'] for t in ['SPY','QQQ','SPXL','TQQQ']}).loc['2011-01-03':cutoff]
    if not price_frame.notna().all().all() or not (price_frame>0).all().all(): raise ValueError('Incomplete adjusted fund history')
    prices=dict(tickers=list(price_frame.columns),start=str(price_frame.index[0].date()),end=cutoff,
        dates=[str(t.date()) for t in price_frame.index],prices=price_frame.to_numpy().tolist())
    rows=[]
    for ticker in ['SPY','QQQ','TQQQ','SPXL']:
        series=frames[ticker]['Adj Close'].loc['2026-01-01':cutoff]
        rows.append(row(ticker,ticker,series,series.iloc[0]))
    fund_group=group('funds','Index and leveraged funds','2026-01-02',cutoff,rows,'daily',
        'Actual adjusted ETF prices include fund expenses and distributions. No added commissions or taxes. Daily leverage is not annual leverage.',
        'One initial investment at the first January close; buy and hold.')
    suite=runpy.run_path(str(BACK/'scripts/published_suite/run_suite.py'))
    closes=pd.DataFrame({ticker:f['Adj Close'] for ticker,f in frames.items()})
    opens=pd.DataFrame({ticker:f.Open*f['Adj Close']/f.Close for ticker,f in frames.items()})
    specs=json.loads((BACK/'scripts/published_suite/protocol.json').read_text())['strategies']
    rows=[];cache={}
    for identifier,name in [(s['id'],s['name']) for s in specs]+[('SPY','SPY'),('QQQ','QQQ')]:
        replay=suite['replay'](identifier,opens,closes,'2026-01-01',cutoff,cache)
        rows.append(row(identifier,name,pd.Series(replay['values'],index=replay['dates'])))
    published=group('published','Published strategy ETF adaptations','2026-01-02',cutoff,rows,'daily',
        'Unchanged frozen five ETF adaptations; fund expenses embedded. Zero cash yield. No parameter search.',
        'Signals at prior month-end close; rebalance at next session open, including first January open.')
    updated={**previous,'as_of':now.date().isoformat(),'latest_fund_session':cutoff,
        'groups':[fund_group if g['id']=='funds' else published if g['id']=='published' else g for g in previous['groups']],
        'source_manifest':[m for m in previous['source_manifest'] if not m.get('file','').startswith(('provider/','provider-refresh/'))]+sources}
    updated.pop('artifact_sha256',None)
    # Stage both artifacts and validate them before replacing the published files.
    stage=output/'staged-fund-refresh';stage.mkdir(exist_ok=True)
    def write(stem,data,**metadata):
        raw=gzip.compress(json.dumps(data,allow_nan=False,separators=(',',':')).encode(),mtime=0)
        (stage/f'{stem}.json.gz').write_bytes(raw)
        (stage/f'{stem}.manifest.json').write_text(json.dumps(dict(sha256=hashlib.sha256(raw).hexdigest(),**metadata),indent=2)+'\n')
    write('etf-prices-v2',prices,rows=len(price_frame),source_manifest=sources)
    write('strategy-2026-ytd-v1',updated)
    strategy_coverage.load(stage)
    import fund_simulator
    old_root=fund_simulator.ROOT
    try:
        fund_simulator.ROOT=stage;fund_simulator._load_prices('etf-prices-v2')
    finally: fund_simulator.ROOT=old_root
    for name in ['etf-prices-v2','strategy-2026-ytd-v1']:
        for suffix in ['.json.gz','.manifest.json']:
            (destination/(name+suffix)).write_bytes((stage/(name+suffix)).read_bytes())
    print(json.dumps({'status':'refreshed','latest_fund_session':cutoff,'tickers':len(frames),
        'unchanged_group_dates':{g['id']:g['end'] for g in updated['groups'] if g['id'] not in ('funds','published')}}))


if __name__=='__main__': main()
