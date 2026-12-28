"""Fresh annual app-paper accounts and strictly inception-known source context."""
import numpy as np,pandas as pd
from execution import new_book,plan,advance
def annual(ticker,records,receipts,stock,cash,cal):
 lookup={r['session']:i for i,r in enumerate(records)};rows=[];trades=[];missing=[];checks=0
 for year in range(2021,2026):
  idx=cal.searchsorted(pd.Timestamp(f'{year}-01-01'));ds=cal[idx:idx+252];seed=str(cal[idx-1].date());dates=[str(d.date()) for d in ds]
  if len(ds)!=252 or any(d not in lookup for d in [seed]+dates):missing.append({'ticker':ticker,'year':year,'reason':'No complete252-session window with actual-app prior-close signal'});continue
  s=records[lookup[seed]]['state'];rec=receipts[lookup[seed]];dt=pd.Timestamp(seed);hist_count=stock.index.searchsorted(dt,side='right')-stock.index.searchsorted(dt-pd.DateOffset(years=2))
  ma_bucket='MA200_fallback' if hist_count<200 else 'above_MA200' if s['price']>s['ma200'] else 'at_or_below_MA200'
  contexts={'entry_action':rec['action'],'structural_state':s.get('state') or 'UNAVAILABLE','benchmark_regime':s.get('market_regime') or 'unknown','trend_leadership':ma_bucket+'|'+('leader' if s.get('rs',0)>=1 else 'laggard'),'source_observations':int(hist_count),'feature_cutoff':seed}
  v=stock.loc[dates];bars=[(float(b.Open),float(b.Close),float(b['Stock Splits']) or 1.,float(b.Dividends)) for _,b in v.iterrows()]
  for cm in ['lagged_yield','zero_yield']:
   book=new_book();book,_=plan(book,ticker,s,rec,seed,'APP_FIXED');hq=0.;hc=100000.;hcurve=[];curve=[];gaps=[];days=[]
   for i,(d,bar) in enumerate(zip(dates,bars)):
    gap=cash[d]['cash_gap'] if i and cm=='lagged_yield' else 1.;day=cash[d]['cash_day'] if cm=='lagged_yield' else 1.;gaps.append(gap);days.append(day);op,cl,sp,dv=bar
    if i==0:hq=25000/op;hc=75000.
    else:hq*=sp;hc+=hq*dv
    hc*=gap*day;hcurve.append(hc+hq*cl)
    book=advance(book,bar,d,gap,day);curve.append(book['equity']);r=records[lookup[d]];rr=receipts[lookup[d]];book,_=plan(book,ticker,r['state'],rr,d,'APP_FIXED')
   b=np.array(bars);shares=25000/b[0,0]*np.cumprod(np.r_[1.,b[1:,2]]);growth=np.cumprod(np.array(gaps)*days);div=shares*b[:,3];div[0]=0.;expected=shares*b[:,1]+(75000.+np.cumsum(div/growth*np.array(gaps)*days))*growth;assert np.allclose(hcurve,expected,rtol=1e-11,atol=2e-6);checks+=252
   a=np.r_[100000.,curve];ha=np.r_[100000.,hcurve]
   rows.append({'ticker':ticker,'year':year,'cash_model':cm,'start':dates[0],'end':dates[-1],**contexts,'app_return_pct':curve[-1]/1000-100,'hold_return_pct':hcurve[-1]/1000-100,'gap_vs_hold_account_pp':(curve[-1]-hcurve[-1])/1000,'gap_normalized_stock_budget_pp':(curve[-1]-hcurve[-1])/250.,'app_drawdown_pct':float((a/np.maximum.accumulate(a)-1).min()*100),'hold_drawdown_pct':float((ha/np.maximum.accumulate(ha)-1).min()*100),'fills':len(book['fills']),'trims':sum(f['kind']=='trim' for f in book['fills']),'stop_raises':len(book['raises'])})
   trades.extend(dict(ticker=ticker,year=year,cash_model=cm,**f) for f in book['fills'])
 return rows,trades,missing,checks
