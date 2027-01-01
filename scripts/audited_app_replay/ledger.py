"""Explicit source-backed paper execution; discretionary conventions are named, not hidden."""
import copy
import decision_contract
import missing_history
import position_management
import portfolio_context


def receipt(ticker, state, day):
    trigger = state.get("trigger") or {}
    payload = {**state, "trigger_summary": trigger.get("summary") if isinstance(trigger, dict) else None}
    rec = decision_contract.build_decision_receipt(ticker, payload,
        engine_version="rules-2026.12-b", captured_at=day+"T23:00:00+00:00")
    return missing_history.attach(rec, state)

def new_book():return {'cash':100000.,'shares':0.,'average_entry':None,'stop':None,'target':None,'trimmed':False,'pending':None,'fills':[],'cancels':[],'raises':[],'first_buy':None}
def holding(book):return {'shares':book['shares'],'entry_price':book['average_entry'],'average_cost':book['average_entry'],'stop_price':book['stop'],'target1_price':book['target'],'source':'holding'}
def clone(book):
    p=dict(book)
    for k in ['fills','cancels','raises']:p[k]=list(book[k])
    return p
def plan(book,ticker,state,rec,day,mode):
    p=clone(book);p['pending']=None;action='Flat';detail=None
    if missing_history.is_insufficient(state): return p, None
    if p['shares']>0:
        # Exact position_assessment API overrides, not raw unrounded engine price.
        owned_state={**state,'price':rec['price'],'action':rec['action']}
        h=position_management.position_management_read(holding(p),owned_state);action=h['action'] if h else 'Unavailable';detail=h
        if mode=='ENTRY_HOLD':return p,detail
        if action=='Exit':p['pending']={'kind':'exit','decision_close':day,'advice':action};return p,detail
        if action in {'Take profit','Trim'}:
            if mode=='APP_FIXED' and not p['trimmed']:
                p['pending']={'kind':'trim','fraction':1/3,'new_stop':max(p['stop'] or 0.,p['average_entry']),'decision_close':day,'advice':action}
            return p,detail
        if action=='Raise stop':
            if mode=='APP_FIXED':
                level=max(p['stop'] or 0.,p['average_entry'])
                if p['stop'] is None or level>p['stop']+1e-10:p['pending']={'kind':'raise_stop','new_stop':level,'decision_close':day,'advice':action}
            return p,detail
        if action!='Hold':return p,detail
    if mode=='ENTRY_HOLD' and p['first_buy'] is not None:return p,detail
    if rec['action'] not in {'enter_now','accumulate'}:return p,detail
    stop=rec['invalidation']['price'];price=rec['price']
    if stop is None or not 0<stop<price:
        p['cancels'].append({'decision_close':day,'kind':'invalid_close_invalidation','stop':stop,'price':price});return p,detail
    tstate={'action':rec['action'],'entry_size':rec.get('entry_size'),'entry':price,'price':price,'stop':stop}
    recommendation=portfolio_context.portfolio_recommendation(ticker,tstate,{ticker:holding(p)} if p['shares'] else {},{ticker:price},{ticker:'Unknown'},account_size=100000.,risk_per_trade=.01,max_position_pct=.25)
    dollars=recommendation['incremental_weight_pct']/100*100000.
    if dollars>1e-8:
        p['pending']={'kind':'buy','dollars':dollars,'stop':stop,'target':state.get('t1'),'decision_close':day,'advice':action,'entry_action':rec['action'],'entry_size':rec.get('entry_size'),'sizing':recommendation}
    return p,detail
def advance(book,bar,day,gap,dayfactor):
    p=clone(book);op,cl,sp,dv=bar;p['shares']*=sp
    for k in ['average_entry','stop','target']:
        if p[k] is not None:p[k]/=sp
    p['cash']=(p['cash']+p['shares']*dv)*gap;order=p.pop('pending');p['pending']=None
    if order:
        assert order['decision_close']<day
        kind=order['kind']
        if kind in ['exit','trim'] and p['shares']>0:
            q=p['shares'] if kind=='exit' else p['shares']*order['fraction'];notional=q*op;p['cash']+=notional;p['shares']-=q
            p['fills'].append({'decision_close':order['decision_close'],'execution_open':day,'side':'sell','kind':kind,'advice':order['advice'],'price':op,'shares':q,'notional':notional})
            if kind=='exit':
                p['shares']=0.;p['average_entry']=None;p['stop']=None;p['target']=None;p['trimmed']=False
            else:p['trimmed']=True
        if kind=='buy':
            planned=order['stop']/sp
            if not 0<planned<op:p['cancels'].append({'decision_close':order['decision_close'],'execution_open':day,'kind':'invalid_open_invalidation','planned_stop':planned,'open':op})
            else:
                amount=min(order['dollars'],p['cash'],max(0.,p.get('position_cap',25000.)-p['shares']*op))
                if amount>1e-8:
                    was=p['shares'];q=amount/op;p['cash']-=amount;p['shares']+=q
                    p['average_entry']=((p['average_entry'] or 0.)*was+op*q)/p['shares']
                    if was==0:
                        p['stop']=planned;p['target']=order['target']/sp if order.get('target') is not None else None;p['trimmed']=False
                        if p['first_buy'] is None:p['first_buy']=day
                    p['fills'].append({'decision_close':order['decision_close'],'execution_open':day,'side':'buy','kind':'add' if was else 'entry','advice':order['advice'],'entry_action':order['entry_action'],'entry_size':order['entry_size'],'price':op,'shares':q,'notional':amount})
        if kind in ['trim','raise_stop'] and p['shares']>0:
            level=order['new_stop']/sp
            if p['stop'] is None or level>p['stop']+1e-10:
                p['raises'].append({'decision_close':order['decision_close'],'effective_open':day,'previous_stop':p['stop'],'new_stop':level,'reason':kind});p['stop']=level
    p['cash']*=dayfactor;p['equity']=p['cash']+p['shares']*cl
    assert p['equity']>0 and p['cash']>=-1e-7;return p


def plan_full_technical(book, state, rec, day):
    """Separate fully invested technical control; no app sizing/partial PM actions."""
    import position_policy
    p=clone(book);p["pending"]=None;p["position_cap"]=1e99
    if missing_history.is_insufficient(state): return p
    if p["shares"] > 0:
        reason=position_policy.full_exit_reason({**state,"price":rec["price"],"action":rec["action"]},p["stop"])
        if reason:p["pending"]={"kind":"exit","decision_close":day,"advice":reason}
    elif rec["action"] in {"enter_now","accumulate"}:
        stop=rec["invalidation"]["price"]
        if stop is not None and 0 < stop < rec["price"]:
            p["pending"]={"kind":"buy","dollars":p["cash"],"stop":stop,"target":None,
                          "decision_close":day,"advice":"Technical entry","entry_action":rec["action"],"entry_size":"full_control"}
    return p
