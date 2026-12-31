"""Research replay with explicit traded-close evidence and dated merger entitlements.
No synthetic opening prices or volume. Warrant monetization is a named sensitivity.
"""
from pathlib import Path
import sys,json,hashlib
import numpy as np,pandas as pd
R=Path.cwd();O=R/'outputs/january-baskets-2000s';D=R/'outputs/historical-coverage-review/candidate'
sys.path.insert(0,str(R/'work/january-historical-extension'));from return_ceilings import adjudicate
class Unavailable(Exception):pass

def load_inputs():
 x=pd.read_parquet(D/'prices.parquet',filters=[('date','>=',pd.Timestamp('1997-01-01')),('date','<=',pd.Timestamp('2025-12-31'))],columns=['date','ticker','adj_close','open','close','volume'])
 en=pd.read_csv(O/'ENB-successor.csv',parse_dates=['date']).rename(columns={'Adj Close':'adj_close','Open':'open','Close':'close','Volume':'volume'});en['ticker']='ENB';x=pd.concat([x,en[x.columns]],ignore_index=True)
 interval=pd.read_parquet(D/'membership_intervals.parquet');cal=pd.DatetimeIndex(x[x.ticker.eq('SPY')].date.sort_values());names=sorted(set(x.ticker)|set(interval.ticker));idx={t:i for i,t in enumerate(names)}
 def mat(c):return x.pivot(index='date',columns='ticker',values=c).reindex(index=cal,columns=names).to_numpy()
 a=mat('adj_close');cl=mat('close');op=a*mat('open')/cl;vol=mat('volume');trade=np.ones(a.shape,bool);nt=pd.read_csv(D/'no_trade_days.csv',parse_dates=['date'])
 for z in nt[nt.date.isin(cal)&nt.ticker.isin(idx)].itertuples():trade[cal.get_loc(z.date),idx[z.ticker]]=False
 raw=pd.read_csv(O/'crsp-signed-prices-selected.csv.gz',parse_dates=['date']);raw=raw[raw.date.isin(cal)];raw['label']=raw.label.str.removesuffix('_crsp');raw=raw[raw.label.isin(idx)];signed={};audit=[]
 for z in raw.itertuples():
  if not np.isfinite(z.prc):continue
  j=cal.get_loc(z.date);t=idx[z.label];observed=cl[j,t]
  if np.isfinite(observed):
   if not np.isclose(abs(z.prc),observed,rtol=1e-5,atol=.0001):continue
   signed[(j,t)]=float(z.prc)
 for label,year in [('Q-201103',2011),('EP-201205',2012),('AGN-201503',2015),('JAVA-201001',2010)]:
  j=cal.searchsorted(pd.Timestamp(year,1,1))-1;t=idx[label];audit.append(dict(ticker=label,year=year,signal=str(cal[j].date()),signed_prc=signed.get((j,t)),numeric_volume=vol[j,t],archive_close=cl[j,t]))
 pd.DataFrame(audit).to_csv(O/'recovered-signal-evidence.csv',index=False)
 # Recover missing price prefixes only when a long raw-close overlap validates the identity/basis.
 prefix_log=[]
 for label,g in raw.groupby('label'):
  if label not in idx:continue
  t=idx[label];g=g.sort_values('date');g=g[g.date.isin(cal)].copy();jj=cal.get_indexer(g.date);pr=pd.to_numeric(g.prc,errors='coerce').to_numpy();rr=pd.to_numeric(g.ret,errors='coerce').to_numpy();old=cl[jj,t];pair=np.isfinite(old)&np.isfinite(pr)&(pr!=0)
  if pair.sum()<30 or np.mean(np.isclose(old[pair],np.abs(pr[pair]),rtol=1e-5,atol=.0001))<.98:continue
  overlap=np.flatnonzero(np.isfinite(a[jj,t])&np.isfinite(pr)&(pr!=0))
  if not len(overlap):continue
  anchor=overlap[0];value=a[jj[anchor],t];count=0
  for k in range(anchor-1,-1,-1):
   if jj[k+1]-jj[k]!=1 or not(np.isfinite(rr[k+1]) and rr[k+1]>-1 and np.isfinite(pr[k]) and pr[k]!=0):break
   value=value/(1+rr[k+1])
   if not np.isfinite(a[jj[k],t]):
    a[jj[k],t]=value;cl[jj[k],t]=abs(pr[k]);signed[(jj[k],t)]=float(pr[k]);count+=1
  if count:prefix_log.append(dict(ticker=label,recovered_prefix_days=count,anchor=str(g.date.iloc[anchor].date()),overlap_prices=int(pair.sum())))
 pd.DataFrame(prefix_log).to_csv(O/'formation-prefix-recoveries.csv',index=False)
 # Leave actual volume untouched. Separate booleans represent documented trade/nontrade evidence.
 traded=np.isfinite(vol)&(vol>0)&trade
 for (j,t),p in signed.items():
  if not np.isfinite(vol[j,t]):traded[j,t]=(p>0 and trade[j,t])
 facts={z['ticker']:z for z in json.loads((R/'outputs/recent-strategy-qualification/listing-facts.json').read_text())};facts['CTVA']['public_history_not_before']='2019-05-23'
 for z in json.loads((R/'outputs/january-historical-extension/supplemental-listing-facts.json').read_text())['facts']:facts[z['ticker']]=z
 extra=json.loads((R/'outputs/january-independent-check/additional-qualification-facts.json').read_text());facts.update({z['ticker']:z for z in extra['listing_facts']});bounds={(z['year'],z['ticker']):z for z in extra['ranking_upper_bounds']};events={z['security']:z for z in json.loads((R/'outputs/recent-strategy-qualification/corporate-event-facts.json').read_text())};meta=pd.read_csv(R/'outputs/leaps-market-adaptation/frozen-input-quality.csv');excluded=set(meta[meta.exclude_in_issuer_sensitivity].ticker)
 older=O/'additional-listing-facts.json'
 if older.exists():facts.update({z['ticker']:z for z in json.loads(older.read_text())})
 for z in json.loads((O/'ranking-source-bounds.json').read_text()):bounds[(z['year'],z['ticker'])]=z
 for z in json.loads((O/'corporate-event-facts.json').read_text()):events[z['security']]=dict(effective_date=z['date'],source_url=z['url'])
 return dict(a=a,cl=cl,op=op,vol=vol,traded=traded,trade=trade,cal=cal,names=names,idx=idx,interval=interval,signed=signed,facts=facts,bounds=bounds,events=events,excluded=excluded)

def selections(data,n,cap):
 a=data['a'];cal=data['cal'];names=data['names'];idx=data['idx'];interval=data['interval'];gaps=pd.read_csv(R/'outputs/historical-coverage-review/unresolved-formation.csv');picks={};qualified={};rows=[];adjudications=[]
 for year in range(2000,2026):
  m=pd.Timestamp(year,1,1);j=cal.searchsorted(m);s=j-1;b=cal.searchsorted(m-pd.DateOffset(months=12))-1;members=set(interval.loc[(interval.start<=cal[s])&(interval.end.isna()|(cal[s]<interval.end)),'ticker']);hist=np.isfinite(a[b:s+1]).all(axis=0)&(a[b:s+1]>0).all(axis=0)
  with np.errstate(divide='ignore',invalid='ignore'):score=100*(a[s]/a[b]-1)
  eligible=np.array([t in members and t not in data['excluded'] and not(t in data['events'] and pd.Timestamp(data['events'][t]['effective_date'])<=cal[s]) for t in names])&hist&data['traded'][s]&np.isfinite(score)&(score<cap);ids=sorted(np.flatnonzero(eligible),key=lambda t:(-score[t],names[t]));chosen=ids[:n];bad=[]
  if len(chosen)==n:
   for z in gaps[gaps.month.eq(str(m.date()))].itertuples():
    t=idx[z.ticker];p=data['signed'].get((s,t))
    bound=data['bounds'].get((year,z.ticker),{})
    bound_matches=bound.get('baseline')==str(cal[b].date()) and bound.get('signal')==str(cal[s].date())
    if bound_matches and bound.get('minimum_score_pct',-np.inf)>=cap:res='primary_lower_bound_above_ceiling'
    elif hist[t] and data['traded'][s,t]:res='eligible_observed_or_recovered_formation'
    elif p is not None and hist[t] and np.isfinite(p):res='signed_traded_close_resolved' if p>0 else 'signed_nontrade_bidask_ineligible'
    else:res=adjudicate(z.ticker,year,cal[b],cal[s],score[t],score[chosen[-1]],cap,data['excluded'],data['facts'],data['events'],data['bounds'])
    adjudications.append(dict(year=year,n=n,cap=cap,ticker=z.ticker,score_pct=score[t],resolution=res))
    if res=='unresolved':bad.append(z.ticker)
  picks[year]=chosen;qualified[year]=len(chosen)==n and not bad;rows.append(dict(n=n,cap=cap,year=year,stocks=','.join(names[t] for t in chosen),scores=','.join(str(score[t]) for t in chosen),qualified=qualified[year],unresolved=','.join(bad)))
 return picks,qualified,rows,adjudications

def replay(data,start,end,n,cap,fill,picks,qualified,eventfacts,warrant='mid',settlement_sessions=3,save_components=False):
 cal=data['cal'];a=data['a'];cl=data['cl'];ep=data['op'] if fill=='open' else a;idx=data['idx'];names=data['names'];first=cal.searchsorted(pd.Timestamp(start,1,1));last=cal.searchsorted(pd.Timestamp(end+1,1,1))-1;sp=idx['SPY'];su=10000/ep[first,sp];held={};cash=10000.;receivables=[];daily=[];journal=[];components=[];eventmap={}
 for ev in eventfacts:
  j=cal.searchsorted(pd.Timestamp(ev['date']));eventmap.setdefault(j,[]).append(ev)
 def executable(j,t):return np.isfinite(ep[j,t]) and ep[j,t]>0 and data['traded'][j,t]
 for j in range(first,last+1):
  for ev in eventmap.get(j,[]):
   t=idx[ev['security']];u=held.pop(t,0.)
   if not u:continue
   prev=j-1
   if not(np.isfinite(a[prev,t]) and np.isfinite(cl[prev,t]) and cl[prev,t]>0):raise Unavailable('missing pre-event basis '+ev['security'])
   factor=a[prev,t]/cl[prev,t];nominal=u*factor;extra=ev.get('warrants',0)*ev.get('warrant_'+warrant,0);entitlement=nominal*(ev['cash']+extra);successor_units=0.
   if ev['ratio']:
    dest=idx[ev['successor']]
    if not(np.isfinite(a[j,dest]) and np.isfinite(cl[j,dest]) and cl[j,dest]>0):raise Unavailable('missing successor basis '+ev['successor'])
    # Merger ratios refer to contemporary nominal shares. Yahoo close may already
    # reflect later splits/spinoffs, so use an independently sourced nominal anchor.
    actual_close=ev.get('successor_nominal_close',cl[j,dest]*ev.get('successor_close_multiplier',1.0))
    successor_units=nominal*ev['ratio']/(a[j,dest]/actual_close);held[dest]=held.get(dest,0)+successor_units
   if entitlement:receivables.append((j+settlement_sessions,entitlement))
   journal.append(dict(date=str(cal[j].date()),security=ev['security'],adjusted_units=u,old_basis_factor=factor,nominal_shares=nominal,cash_entitlement=entitlement,successor=ev['successor'],successor_adjusted_units=successor_units,warrant_convention=warrant if ev.get('warrants') else None,source=ev['url']))
  pending=[]
  for settle,value in receivables:
   if settle<=j:cash+=value
   else:pending.append((settle,value))
  receivables=pending
  y=cal[j].year
  if j==first or cal[j-1].year!=y:
   if not qualified[y]:raise Unavailable('unresolved ranking '+str(y))
   if receivables:raise Unavailable('unsettled receivable at rebalance')
   target=picks[y];nav=cash
   for t,u in held.items():
    if not executable(j,t):raise Unavailable('missing outgoing '+fill+' execution '+names[t]+' '+str(cal[j].date()))
    nav+=u*ep[j,t]
   for t in target:
    if not executable(j,t):raise Unavailable('missing incoming '+fill+' execution '+names[t]+' '+str(cal[j].date()))
   held={t:nav/n/ep[j,t] for t in target};cash=0.
  nav=cash+sum(v for _,v in receivables)
  for t,u in held.items():
   if not(np.isfinite(a[j,t]) and a[j,t]>0):raise Unavailable('missing held mark '+names[t]+' '+str(cal[j].date()))
   value=u*a[j,t];nav+=value
   if save_components:components.append(dict(date=str(cal[j].date()),ticker=names[t],value=value))
  if save_components:components.append(dict(date=str(cal[j].date()),ticker='CASH_AND_RECEIVABLES',value=cash+sum(v for _,v in receivables)))
  daily.append((str(cal[j].date()),float(nav),float(su*a[j,sp])))
 d=pd.DataFrame(daily,columns=['date','value','spy_value']);out={}
 for c,p in [('value',''),('spy_value','spy_')]:
  v=np.r_[10000,d[c]];out[p+'final_value']=float(v[-1]);out[p+'drawdown_pct']=float(100*np.min(v/np.maximum.accumulate(v)-1));out[p+'annualized_return_pct']=float(100*((v[-1]/10000)**(365.25/(cal[last]-cal[first]).days)-1))
 return out,d,journal,components

def main():
 f=json.loads((O/'freeze.json').read_text())
 for p,h in f['files'].items():assert hashlib.sha256((R/p).read_bytes()).hexdigest()==h,p
 data=load_inputs();ev=json.loads((O/'corporate-event-facts.json').read_text());results=[];sels=[];adjudications=[];journals=[]
 scopes=sorted({(y,y) for y in range(2000,2010)}|{(2010,2025),(2010,2014),(2015,2025),(2018,2025),(2020,2025)})
 for cap in [150,175,200]:
  for n in [1,5,10]:
   picks,qual,ss,aa=selections(data,n,cap);sels.extend(ss);adjudications.extend(aa)
   for start,end in scopes:
    for fill in ['open','close']:
     conventions=['mid','low','high'] if fill=='close' and start<=2012<=end else ['mid']
     for warrant in conventions:
      scope=dict(n=n,cap=cap,start=start,end=end,fill=fill,warrant=warrant)
      try:
       out,d,j,c=replay(data,start,end,n,cap,fill,picks,qual,ev,warrant,save_components=(cap==200 and start==2010 and end==2025 and fill=='close' and warrant=='mid'));results.append(dict(**scope,**out,status='completed'));journals.extend(dict(**scope,**z) for z in j)
       if cap==200 and start!=end and fill=='close' and warrant=='mid':
        d.to_csv(O/f'daily-top{n}-{start}-{end}-close.csv.gz',index=False,compression={'method':'gzip','mtime':0})
        if c:pd.DataFrame(c).to_csv(O/f'components-top{n}-2010-2025-close.csv.gz',index=False,compression={'method':'gzip','mtime':0})
      except Unavailable as e:results.append(dict(**scope,status='withheld',reason=str(e)))
 pd.DataFrame(results).to_csv(O/'results.csv',index=False);pd.DataFrame(sels).to_csv(O/'selections.csv',index=False);pd.DataFrame(adjudications).to_csv(O/'adjudications.csv',index=False);pd.DataFrame(journals).to_csv(O/'event-journal.csv',index=False);print(pd.DataFrame(results).query('cap==200 and start==2010 and end==2025').to_string(index=False))
if __name__=='__main__':main()
