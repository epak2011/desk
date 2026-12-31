"""Bounded deterministic replay of cached actual ETF histories. No external calls."""
import bisect
import gzip
import hashlib
import json
import math
import statistics
from datetime import date
from functools import lru_cache
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict
from strategy_research import ResearchUnavailable
from fund_expenses import disclosure, portfolio_fee

ROOT = Path(__file__).parent / 'research_artifacts'
TICKERS = ['SPY', 'QQQ', 'SPXL', 'TQQQ']
PRESETS = [('SPY', [1,0,0,0]), ('QQQ', [0,1,0,0]), ('SPXL', [0,0,1,0]), ('TQQQ', [0,0,0,1]), ('50% SPY / 50% QQQ',[.5,.5,0,0]), ('75% QQQ / 25% TQQQ',[0,.75,0,.25]), ('50% QQQ / 50% TQQQ',[0,.5,0,.5]), ('75% SPY / 25% SPXL',[.75,0,.25,0]), ('50% SPY / 50% SPXL',[.5,0,.5,0])]

class FundRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    start: date = date(2011,1,3)
    end: date = date(2025,12,31)
    amount: float = Field(default=10000, ge=1, le=100000000)
    funding: str = 'lump_sum'
    contribution_amount: float = Field(default=0, ge=0, le=100000000)
    contribution_frequency: str = 'none'
    weights: dict[str, float] = Field(default_factory=lambda: {'QQQ':100})

@lru_cache(maxsize=1)
def _prices():
    return _load_prices('etf-prices-v1')

@lru_cache(maxsize=1)
def _prices_latest():
    return _load_prices('etf-prices-v2')

def _load_prices(stem):
    try:
        raw=(ROOT/f'{stem}.json.gz').read_bytes()
        meta=json.loads((ROOT/f'{stem}.manifest.json').read_text())
        if hashlib.sha256(raw).hexdigest()!=meta['sha256']: raise ValueError('digest')
        d=json.loads(gzip.decompress(raw))
        if d['tickers']!=TICKERS or len(d['dates'])!=len(d['prices']) or len(d['dates'])!=meta['rows']: raise ValueError('coverage')
        if d['dates']!=sorted(set(d['dates'])) or any(len(row)!=4 or any(not math.isfinite(x) or x<=0 for x in row) for row in d['prices']): raise ValueError('prices')
        return d, meta['sha256']
    except (OSError,ValueError,KeyError,TypeError,EOFError) as exc:
        raise ResearchUnavailable('Fund price history is unavailable.') from exc

def _cash_flows(dates, amount, funding, contribution_amount=0, contribution_frequency='none'):
    flows=[]
    for i,day in enumerate(dates):
        new_month=i==0 or day[:7]!=dates[i-1][:7]
        new_year=i>0 and day[:4]!=dates[i-1][:4]
        if funding=='recurring':flow=amount if new_month else 0.
        elif i==0:flow=amount
        else:flow=contribution_amount if (contribution_frequency=='monthly' and new_month) or (contribution_frequency=='annual' and new_year) else 0.
        flows.append(flow)
    return flows

def _account(dates, prices, weights, amount, funding, schedule, contribution_amount=0, contribution_frequency='none'):
    shares=[0.]*4; cash=0.; previous=0.; unit=1.; high=1.; drawdown=0.; contributed=0.; month=None
    points=[]; annual=[]; year=dates[0][:4]; year_unit=1.; purchase_count=0
    flows=_cash_flows(dates,amount,funding,contribution_amount,contribution_frequency)
    for i,(day,row,flow) in enumerate(zip(dates,prices,flows)):
        if day[:4]!=year:
            annual.append({'year':int(year),'return_pct':(unit/year_unit-1)*100})
            year=day[:4];year_unit=unit
        first_month=day[:7]!=month
        cash+=flow;contributed+=flow
        buy = flow>0 if funding=='lump_sum' else first_month and (schedule=='monthly' or int(day[5:7])%3==0)
        if buy:
            for j,weight in enumerate(weights): shares[j]+=cash*weight/row[j]
            if cash>0:purchase_count+=1
            cash=0.
        value=sum(s*p for s,p in zip(shares,row))+cash
        if previous>0:unit*=(value-flow)/previous
        high=max(high,unit);drawdown=min(drawdown,unit/high-1)
        if i==0 or i==len(dates)-1 or dates[i+1][:7]!=day[:7]:points.append({'date':day,'value':value,'contributions':contributed})
        previous=value;month=day[:7]
    annual.append({'year':int(year),'return_pct':(unit/year_unit-1)*100})
    returns=[a['return_pct'] for a in annual]
    days=(date.fromisoformat(dates[-1])-date.fromisoformat(dates[0])).days
    return {'final_value':value,'contributions':contributed,'profit':value-contributed,'total_return_pct':(unit-1)*100,'annualized_return_pct':(unit**(365.25/days)-1)*100,'max_drawdown_pct':drawdown*100,'median_year_pct':statistics.median(returns),'mean_year_pct':statistics.mean(returns),'best_year_pct':max(returns),'worst_year_pct':min(returns),'annual':annual,'points':points,'purchases':purchase_count}

def simulate(request: FundRequest, completed_years_only=False, price_snapshot=None):
    data,digest=_prices_latest() if request.end>date(2025,12,31) else _prices()
    if price_snapshot is not None:
        import research_refresh
        current=price_snapshot
        if current is not None:
            research_refresh.validate_prices(current)
            if current['end'] >= data['end']:
                data=current
                digest=hashlib.sha256(json.dumps(current,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    start,end=request.start.isoformat(),request.end.isoformat()
    if request.funding not in ['lump_sum','recurring']:raise ValueError('Choose one-time or recurring funding.')
    if request.contribution_frequency not in ['none','monthly','annual']:raise ValueError('Choose no additional deposits, monthly, or annual deposits.')
    if (request.contribution_frequency=='none') != (request.contribution_amount==0):raise ValueError('Additional deposits require a positive amount and a monthly or annual frequency.')
    if request.funding=='recurring' and request.contribution_frequency!='none':raise ValueError('Use an initial investment with additional deposits, or the separate monthly-versus-quarterly funding comparison.')
    if start<data['start'] or end>data['end'] or start>=end:raise ValueError(f"Choose dates from {data['start']} through {data['end']}, with end after start.")
    if not request.weights or len(request.weights)>4 or any(t not in TICKERS or not math.isfinite(v) or v<0 or v>100 for t,v in request.weights.items()) or not math.isclose(sum(request.weights.values()),100,abs_tol=1e-8):raise ValueError('Portfolio weights must be nonnegative percentages totaling 100 across SPY, QQQ, SPXL and TQQQ.')
    lo=bisect.bisect_left(data['dates'],start);hi=bisect.bisect_right(data['dates'],end)
    dates=data['dates'][lo:hi];prices=data['prices'][lo:hi]
    if len(dates)<2:raise ValueError('Choose at least two trading sessions.')
    custom=[request.weights.get(t,0)/100 for t in TICKERS]
    portfolios=PRESETS+[('Your portfolio',custom)]
    schedules=['lump_sum'] if request.funding=='lump_sum' else ['monthly','quarterly']
    rows=[]
    for name,weights in portfolios:
        for schedule in schedules:
            rows.append({'id':str(len(rows)),'name':name,'frequency':schedule,'weights':dict(zip(TICKERS,weights)),**_account(dates,prices,weights,request.amount,request.funding,schedule,request.contribution_amount,request.contribution_frequency)})
    partial=[]
    for year in sorted(set(day[:4] for day in dates)):
        first=data['dates'][bisect.bisect_left(data['dates'],year+'-01-01')]
        last=data['dates'][bisect.bisect_right(data['dates'],year+'-12-31')-1]
        # A cache ending during the year is not a complete calendar year.
        import research_refresh
        cal=research_refresh.calendar(int(year))
        year_end=str(cal.sessions_in_range(year+'-12-01',year+'-12-31')[-1].date())
        terminal_partial=dates[-1]<year_end
        if dates[0]>first or dates[-1]<last or terminal_partial:partial.append(int(year))
    completed=[int(y) for y in sorted(set(day[:4] for day in dates)) if int(y) not in partial]
    spy=rows[0];qqq=next(r for r in rows if r['name']=='QQQ' and r['frequency']==schedules[0])
    for row in rows:
        row['purchase_mix_gross_expense_pct']=portfolio_fee(row['weights'])
        row['illustrative_gross_cost_per_10000']=row['purchase_mix_gross_expense_pct']*100
        complete_returns=[a['return_pct'] for a in row['annual'] if a['year'] in completed]
        row['completed_year_stats']={'mean_pct':statistics.mean(complete_returns) if complete_returns else None,'median_pct':statistics.median(complete_returns) if complete_returns else None}
        for key in ['spy','qqq']:
            control=next(r for r in rows if r['name']==key.upper() and r['frequency']==(row['frequency'] if completed_years_only else schedules[0]))
            row['gap_'+key]=row['final_value']-control['final_value']
            gaps=[a['return_pct']-b['return_pct'] for a,b in zip(row['annual'],control['annual']) if not completed_years_only or a['year'] in completed]
            row['years_'+key]={'better':sum(g>1e-8 for g in gaps),'same':sum(abs(g)<=1e-8 for g in gaps),'worse':sum(g< -1e-8 for g in gaps),'denominator':len(gaps)}
    inputs=request.model_dump(mode='json')
    additional={}
    if request.contribution_frequency=='none':
        inputs.pop('contribution_frequency');inputs.pop('contribution_amount')
    else:
        flows=_cash_flows(dates,request.amount,request.funding,request.contribution_amount,request.contribution_frequency)
        additional={'cash_flows':[{'date':day,'amount':flow,'kind':'initial' if i==0 else 'additional'} for i,(day,flow) in enumerate(zip(dates,flows)) if flow>0], 'contribution_note':'Initial capital is invested at the first selected trading close. Additional monthly deposits begin the next calendar month; annual deposits begin the next January. Each is invested at that period\'s first observed trading close. All portfolios and benchmarks receive identical deposits.'}
    return {'schema_version':1,'study_id':'fund_simulator_v1','research_only':True,'eligible_to_implement':False,'request':inputs,'price_sha256':digest,'start':dates[0],'end':dates[-1],'results':rows,'partial_years':partial,**additional,**({'completed_years':completed,'data_through':data['end']} if completed_years_only else {}),'expenses':disclosure(), 'note':'Own scenario comparison, not a reproduction of undisclosed Instagram rules. Actual ETF history only. Weights allocate purchases without rebalancing. Commissions/taxes/cash yield zero; fund expenses and financing embedded. Recurring cash is available monthly; quarterly buys first sessions of March, June, September and December.'}

def simulate_current(request: FundRequest):
    import research_refresh
    return simulate(request,completed_years_only=True,price_snapshot=research_refresh.read('funds'))


def render(st):
    import pandas as pd
    st.header('Build your investment comparison')
    history,_=_prices_latest();latest=date.fromisoformat(history['end'])
    with st.form('fund_scenario'):
        funding=st.selectbox('How money goes in',['lump_sum','recurring'],format_func=lambda v:'One-time investment' if v=='lump_sum' else 'Money available monthly')
        amount=st.number_input('Amount ($) — upfront or available each month',min_value=1.,max_value=100000000.,value=10000.)
        contribution_frequency=st.selectbox('Additional deposits',['none','monthly','annual'],format_func=lambda v:{'none':'None','monthly':'Each month','annual':'Each January'}[v]) if funding=='lump_sum' else 'none'
        contribution_amount=st.number_input('Amount per additional deposit ($)',min_value=1.,max_value=100000000.,value=1000.) if contribution_frequency!='none' else 0.
        start=st.date_input('From',value=date(2011,1,3),min_value=date(2011,1,3),max_value=latest)
        end=st.date_input('To',value=latest,min_value=date(2011,1,4),max_value=latest)
        weights={ticker:st.number_input(ticker+' allocation %',min_value=0.,max_value=100.,value=100. if ticker=='QQQ' else 0.) for ticker in TICKERS}
        run=st.form_submit_button('Run comparison')
    if run or 'fund_scenario_result' not in st.session_state:
        try:st.session_state['fund_scenario_result']=simulate_current(FundRequest(start=start,end=end,amount=amount,funding=funding,weights=weights,contribution_amount=contribution_amount,contribution_frequency=contribution_frequency))
        except (ValueError,ResearchUnavailable) as exc:st.error(str(exc));return
    d=st.session_state['fund_scenario_result']
    st.caption(f"Applied scenario: {d['start']}–{d['end']} · {d['request']['funding']} · ${d['request']['amount']:,.0f}")
    lines={f"{r['name']} · {r['frequency']}":pd.Series({p['date']:p['value'] for p in r['points']}) for r in d['results'] if r['name'] in ['Your portfolio','SPY','QQQ']}
    st.line_chart(pd.DataFrame(lines))
    st.dataframe([{'Portfolio':r['name'],'Schedule':r['frequency'],'Ending balance':r['final_value'],'Profit':r['profit'],'Median completed year %':r['completed_year_stats']['median_pct'],'Average completed year %':r['completed_year_stats']['mean_pct'],'Max drawdown %':r['max_drawdown_pct']} for r in d['results']],hide_index=True)
    st.caption('Partial years excluded from complete-year averages and win counts: '+', '.join(map(str,d['partial_years'])))
    st.caption(d['note'])
    st.subheader('Fund expenses — already reflected in historical returns')
    st.dataframe(d['expenses']['funds'],hide_index=True)
    st.caption(d['expenses']['treatment'])
