"""Deterministic actual-fund timing research. No credentials or network calls."""
from pathlib import Path
from datetime import date
from bisect import bisect_left,bisect_right
from collections import defaultdict,deque
import csv,gzip,hashlib,json,math,statistics,sys
ROOT=Path(__file__).resolve().parent
CAPITAL=10000.
HORIZONS=[1,3,5,10]
THRESHOLDS=list(range(5,51,5))

def load_source(root=ROOT/'source'):
    manifest=json.loads((root/'manifest.json').read_text());frames={}
    for item in manifest:
        raw=(root/item['file']).read_bytes()
        assert hashlib.sha256(raw).hexdigest()==item['sha256']
        rows=list(csv.DictReader(raw.decode().splitlines()));frame={}
        for r in rows:
            day=r['Date'][:10];o,c,a=map(float,[r['Open'],r['Close'],r['Adj Close']])
            assert all(math.isfinite(v) and v>0 for v in [o,c,a])
            assert day not in frame
            frame[day]={'open':o*a/c,'close':a,'signal_close':c}
        frames[item['ticker']]=frame
    dates=sorted(set.intersection(*(set(frames[t]) for t in ['SPY','QQQ','TQQQ'])))
    assert dates[-1]=='2026-12-18'
    return dates,frames,manifest

def trailing_drawdowns(values,window=252):
    highs=deque();out=[]
    for i,v in enumerate(values):
        while highs and highs[0]<=i-window:highs.popleft()
        while highs and values[highs[-1]]<=v:highs.pop()
        highs.append(i)
        out.append(v/values[highs[0]]-1 if i>=window-1 else None)
    return out

def endpoint(dates,origin,years):
    d=date.fromisoformat(dates[origin]);target=d.replace(year=d.year+years).isoformat()
    return bisect_right(dates,target)-1 if target<=dates[-1] else None

def first_fill(drawdowns,origin,end,threshold):
    # Earliest allowed signal is previous session: no pre-cash execution.
    for signal in range(max(0,origin-1),end):
        if drawdowns[signal] is not None and drawdowns[signal]<=-threshold/100+1e-12:
            return max(origin,signal+1),signal
    return None,None

def account(dates,frame,origin,end,fill):
    if fill is None:return dict(ending=CAPITAL,return_pct=0.,drawdown_pct=0.,recovery_days=None,ever_below_initial=False)
    base=frame[dates[fill]]['open'];high=CAPITAL;dd=0.;below=False;recovery=None
    for i in range(fill,end+1):
        value=CAPITAL*frame[dates[i]]['close']/base
        high=max(high,value);dd=min(dd,value/high-1)
        if value<CAPITAL-1e-8:below=True
        elif below and recovery is None:recovery=(date.fromisoformat(dates[i])-date.fromisoformat(dates[fill])).days
    return dict(ending=value,return_pct=(value/CAPITAL-1)*100,drawdown_pct=dd*100,recovery_days=recovery,ever_below_initial=below)

def classify(value):return 'negative' if value < -5 else 'positive' if value > 5 else 'flat'

def prior_return(frame,year):
    before=sorted(d for d in frame if d[:4]==str(year-1));current=sorted(d for d in frame if d[:4]==str(year))
    if not before or not current or current[0][5:7]!='01' or current[-1][5:7]!='12':return None
    return (frame[current[-1]]['close']/frame[before[-1]]['close']-1)*100

def percentile(values,q):
    x=sorted(values);pos=(len(x)-1)*q;lo=int(pos);hi=math.ceil(pos)
    return x[lo]+(x[hi]-x[lo])*(pos-lo)

def summarize(rows):
    n=len(rows)
    if not n:return None
    returns=[r['account']['return_pct'] for r in rows]
    comparisons={}
    for key in ['TQQQ','QQQ','SPY']:
        gaps=[r['account']['ending']-r['controls'][key]['ending'] for r in rows]
        b=sum(v>.01 for v in gaps);s=sum(abs(v)<=.01 for v in gaps);w=n-b-s
        comparisons[key]=dict(better=b,same=s,worse=w,denominator=n,better_pct=100*b/n,same_pct=100*s/n,worse_pct=100*w/n,median_gap_dollars=statistics.median(gaps))
    return dict(n=n,first_origin=rows[0]['origin'],last_origin=rows[-1]['origin'],distinct_origin_years=len({r['origin'][:4] for r in rows}),mean_return_pct=statistics.mean(returns),median_return_pct=statistics.median(returns),p10_return_pct=percentile(returns,.1),p90_return_pct=percentile(returns,.9),worst_return_pct=min(returns),median_ending=statistics.median(r['account']['ending'] for r in rows),loss_count=sum(v<0 for v in returns),loss_pct=100*sum(v<0 for v in returns)/n,worst_drawdown_pct=min(r['account']['drawdown_pct'] for r in rows),never_triggered=sum(r['fill'] is None for r in rows),median_wait_sessions=statistics.median(r['wait_sessions'] for r in rows),comparisons=comparisons)

def build():
    dates,frames,manifest=load_source();monthly=[i for i,d in enumerate(dates) if d>='2011-01-01' and (i==0 or d[:7]!=dates[i-1][:7])]
    drawdowns={}
    for t in ['QQQ','TQQQ']:
        own_dates=sorted(frames[t]);own_dd=trailing_drawdowns([frames[t][d]['signal_close'] for d in own_dates]);lookup=dict(zip(own_dates,own_dd))
        drawdowns[t]=[lookup[d] for d in dates]
    accounts={};rows=[];regimes=[];coverage=[]
    def acc(t,o,e,f):
        key=t,o,e,f
        if key not in accounts:accounts[key]=account(dates,frames[t],o,e,f)
        return accounts[key]
    for h in HORIZONS:
        eligible=[(o,endpoint(dates,o,h)) for o in monthly];mature=[(o,e) for o,e in eligible if e is not None]
        coverage.append(dict(horizon=h,total_origins=len(monthly),mature_origins=len(mature),immature_origins=len(monthly)-len(mature)))
        for o,e in mature:
            controls={t:acc(t,o,e,o) for t in ['TQQQ','QQQ','SPY']}
            base=dict(origin=dates[o],end=dates[e],horizon=h,origin_year=int(dates[o][:4]),era='early' if dates[o]<'2018-01-01' else 'later',controls=controls)
            for basis in ['QQQ','TQQQ']:
                if o==0 or drawdowns[basis][o-1] is None:continue
                for threshold in THRESHOLDS:
                    f,s=first_fill(drawdowns[basis],o,e,threshold)
                    rows.append(dict(**base,basis=basis,threshold=threshold,signal=dates[s] if s is not None else None,fill=dates[f] if f is not None else None,wait_sessions=(f-o) if f is not None else e-o+1,account=acc('TQQQ',o,e,f)))
            if dates[o][5:7]=='01':
                year=int(dates[o][:4])-1
                for basis in ['QQQ','TQQQ']:
                    source=frames['QQQ-warmup'] if basis=='QQQ' and year==2010 else frames[basis]
                    previous=prior_return(source,year)
                    if previous is not None:regimes.append(dict(**base,basis=basis,prior_year=year,prior_return_pct=previous,regime=classify(previous),fill=dates[o],wait_sessions=0,account=controls['TQQQ']))
    groups=defaultdict(list)
    for r in rows:groups[r['basis'],r['threshold'],r['horizon'],r['era']].append(r);groups[r['basis'],r['threshold'],r['horizon'],'all'].append(r)
    pullback=[dict(basis=b,threshold=t,horizon=h,era=e,**summarize(v)) for (b,t,h,e),v in groups.items()]
    groups=defaultdict(list)
    for r in regimes:groups[r['basis'],r['horizon'],r['regime']].append(r)
    prior=[dict(basis=b,horizon=h,regime=g,**summarize(v)) for (b,h,g),v in groups.items()]
    annual_groups=defaultdict(list)
    for r in rows:annual_groups[r['basis'],r['threshold'],r['horizon'],r['origin_year']].append(r)
    annual=[dict(basis=b,threshold=t,horizon=h,year=y,**summarize(v)) for (b,t,h,y),v in annual_groups.items()]
    return dict(schema_version=1,study_id='tqqq_entry_timing_v1',research_only=True,eligible_to_implement=False,initial_capital=CAPITAL,data_through=dates[-1],first_tqqq_observation=dates[0],protocol=(ROOT/'PROTOCOL.md').read_text(),protocol_sha256=hashlib.sha256((ROOT/'PROTOCOL.md').read_bytes()).hexdigest(),sources=manifest,horizons=HORIZONS,thresholds=THRESHOLDS,coverage=coverage,warmup_exclusions={t:[dates[o] for o in monthly if o==0 or drawdowns[t][o-1] is None] for t in ['QQQ','TQQQ']},pullback_summaries=pullback,prior_year_summaries=prior,origin_year_summaries=annual,prior_year_cohorts=regimes,pullback_cohorts=rows,limitations=['Actual TQQQ history begins after the 2008 crisis and omits the dot-com crash.','Overlapping origins are dependent observations; long horizons have very few distinct economic eras.','Conditional post-year returns do not prove waiting for that condition improves returns.','Historical thresholds were predeclared for this study; the best result is not an independently validated future rule.','Recovery is first recovery of original capital after a daily-close loss, not recovery of every later peak.','Adjusted-price total-return execution is a reinvestment approximation; no intraday drawdown, personal taxes or transaction costs.'])

def save(d):
    out=Path(__file__).resolve().parents[2]/'research_artifacts';out.mkdir(exist_ok=True)
    raw=gzip.compress(json.dumps(d,separators=(',',':'),allow_nan=False).encode(),mtime=0)
    (out/'tqqq-timing-v1.json.gz').write_bytes(raw)
    (out/'tqqq-timing-v1.manifest.json').write_text(json.dumps(dict(sha256=hashlib.sha256(raw).hexdigest(),protocol_sha256=d['protocol_sha256'],pullback_cohorts=len(d['pullback_cohorts']),prior_year_cohorts=len(d['prior_year_cohorts']),data_through=d['data_through']),indent=2))
    print(json.dumps(dict(coverage=d['coverage'],pullback_cohorts=len(d['pullback_cohorts']),prior_year_cohorts=len(d['prior_year_cohorts']),bytes=len(raw))))
if __name__=='__main__':save(build())
