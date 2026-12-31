"""Fresh January accounts in adjusted-total-return units, fully reconciled to cash."""
import math
import statistics
from datetime import date
import research_refresh

IDS=["top1","top3","top5","SPY","QQQ"]
NAMES={"top1":"Top 1","top3":"Top 3","top5":"Top 5","SPY":"SPY","QQQ":"QQQ"}
BASIS="Dividend/split-adjusted total-return units, not broker share counts or executions. Cash earns zero; no added deposits, commissions or taxes."


def replay(prices,selections,dates,start_year=2026,end=None,events=None):
    end=end or dates[-1]
    selected={int(r["year"]):r for r in selections}
    start=selected[start_year]["purchase_date"]
    days=[d for d in dates if start<=d<=end]
    if len(days)<2 or days[0]!=start: raise ValueError("At least two matched sessions from the January entry are required")
    years=sorted({int(d[:4]) for d in days})
    for year in years:
        if year not in selected: raise ValueError("Annual selection not verified")
    rows=[]
    for account in IDS:
        cash=10000.; holdings={}; journal=[]; points=[]; snapshots=[]; annual=[]; prior=10000.; year=days[0][:4]; year_open=10000.; peak=10000.; dd=0.
        def trade(day,ticker,side,value,override_price=None,source=None):
            nonlocal cash
            price=override_price if override_price is not None else prices[ticker][day]
            if not math.isfinite(price) or price<=0: raise ValueError("Unresolved holding price")
            units=value/price
            before=cash
            if side in ("sell","cash_conversion"): cash+=value;holdings.pop(ticker)
            else: cash-=value;holdings[ticker]=units
            if abs(cash)<1e-8:cash=0.
            if cash < -1e-6:raise ValueError("Negative cash")
            journal.append({"date":day,"ticker":ticker,"side":side,"units":units,"adjusted_price":price,"value":value,"cash_before":before,"cash_after":cash,**({"source":source} if source else {})})
        for day in days:
            current_year=int(day[:4]); definition=selected[current_year]
            if day[:4]!=year:
                annual.append({"year":int(year),"return_pct":(prior/year_open-1)*100})
                year=day[:4];year_open=prior
            for event in events or []:
                ticker=event['ticker']
                if event['date']==day and ticker in holdings:
                    trade(day,ticker,'cash_conversion',holdings[ticker]*event['cash_per_unit'],event['cash_per_unit'],event['source'])
            if day==start or (account.startswith("top") and day==definition["purchase_date"]):
                for ticker,units in list(holdings.items()): trade(day,ticker,"sell",units*prices[ticker][day])
                tickers=[account] if account in ("SPY","QQQ") else [r["ticker"] for r in definition[account]]
                allocation=cash/len(tickers)
                for ticker in tickers:trade(day,ticker,"buy",allocation)
            assets=[{"ticker":ticker,"units":units,"adjusted_price":prices[ticker][day],"value":units*prices[ticker][day]} for ticker,units in holdings.items()]
            value=cash+sum(a["value"] for a in assets)
            if not math.isfinite(value) or value<=0:raise ValueError("Invalid account value")
            peak=max(peak,value);dd=min(dd,value/peak-1)
            points.append({"date":day,"value":value})
            snapshots.append({"date":day,"cash":cash,"holdings":assets,"value":value})
            prior=value
        annual.append({"year":int(year),"return_pct":(prior/year_open-1)*100})
        # Only actual calendar closes qualify as completed calendar years.
        complete=[a for a in annual if selected[a["year"]].get("year_end") and selected[a["year"]]["year_end"]<=days[-1]]
        row={"id":account,"name":NAMES[account],"final_value":prior,"total_return_pct":(prior/10000-1)*100,"drawdown_pct":dd*100,
             "annual":annual,"completed_years":[a["year"] for a in complete],"mean_year_pct":statistics.mean(a["return_pct"] for a in complete) if complete else None,
             "median_year_pct":statistics.median(a["return_pct"] for a in complete) if complete else None,"points":points,"journal":journal,"ledger":snapshots}
        rows.append(row)
    for row in rows:
        row["comparisons"]={}
        for ticker in ("SPY","QQQ"):
            control=next(r for r in rows if r["id"]==ticker)
            gaps=[a["return_pct"]-b["return_pct"] for a,b in zip(row["annual"],control["annual"],strict=True) if a["year"] in row["completed_years"]]
            row["comparisons"][ticker]={"final_gap":row["final_value"]-control["final_value"],"better":sum(g>.01 for g in gaps),"same":sum(abs(g)<=.01 for g in gaps),"worse":sum(g<-.01 for g in gaps),"years":len(gaps)}
    return {"study_id":"january_fresh_ledger_v1","research_only":True,"initial_capital":10000,"start":days[0],"end":days[-1],"basis":BASIS,"results":rows,"selections":[selected[y] for y in years]}


def current(start_year=2026,end=None,include_ledger=False):
    saved=research_refresh.read("january")
    if not saved: raise ValueError("The refreshed January account is not yet available")
    if end and end>saved["data_through"]:raise ValueError("End date exceeds verified January prices")
    result=replay(saved["prices"],saved["selections"],saved["dates"],start_year,end,saved.get("events",[]))
    result.update(data_through=saved["data_through"],generated_at=saved["generated_at"],source_sha256=saved["source_sha256"])
    if not include_ledger:
        for row in result["results"]:
            row["holdings"]=row["ledger"][-1]
            row.pop("ledger")
    return result
