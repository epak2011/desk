"""Publish local replay evidence only after every requested stock resolves."""
import gzip,json,csv,math
from pathlib import Path
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
import exchange_calendars

MODE_LABELS={'APP_FIXED':'App instructions — fixed interpretation','UNAMBIGUOUS_CONTROL':'App sizing — unambiguous exits only','ENTRY_HOLD':'App-sized entry, then hold','TECHNICAL_FULL':'Fully invested technical control'}

def verdict(gap):return 'better' if gap>.01 else 'worse' if gap<-.01 else 'same'

def nyse_partial_year(start,end):
    """A year is complete only when it covers the first and last NYSE session.

    The archived SPY calendar can end before the NYSE year ends. Comparing an
    observation with that archive's last bar would mark a truncated year complete.
    """
    first,last=pd.Timestamp(start),pd.Timestamp(end)
    if first.year!=last.year:raise ValueError('Annual observation crosses calendar years')
    sessions=exchange_calendars.get_calendar('XNYS').sessions_in_range(f'{first.year}-01-01',f'{first.year}-12-31')
    return bool(first.normalize()!=pd.Timestamp(sessions[0]).tz_localize(None) or last.normalize()!=pd.Timestamp(sessions[-1]).tz_localize(None))

def build(out):
    out=Path(out);manifest=json.loads((out/'manifest.json').read_text())
    if manifest['status']!='complete':raise ValueError('Incomplete/failed run cannot publish results')
    records=[];coverage=[];trades=[];raises=[];cancels=[];rows=[];annual=[];views={}
    for ticker in manifest['requested']:
        p=out/'stocks'/(ticker+'.json.gz')
        record=json.loads(gzip.decompress(p.read_bytes()))
        if record['identity']!=manifest['source_identity']:raise ValueError('Mismatched frozen source identity')
        coverage.append({k:record.get(k) for k in ['ticker','status','reason','phase','start','end','sessions','common_2021_start','reused_calls','recomputed_calls','action_changes_from_prior_tape']})
        if record['status']!='included':continue
        records.append(record);rows+=record['rows']
        record['annual']=[{**row,'partial_year':nyse_partial_year(row['start'],row['end'])} for row in record['annual']]
        annual+=record['annual']
        for field,table in [('fills',trades),('raises',raises),('cancels',cancels)]:
            for mode,items in record[field].items():table.extend({'ticker':ticker,'mode':mode,**item} for item in items)
        dates=pd.DatetimeIndex(record['dates']);monthly=np.r_[np.where(dates.to_period('M')[:-1]!=dates.to_period('M')[1:])[0],len(dates)-1]
        views[ticker]={'dates':[record['dates'][int(i)] for i in monthly], 'start':record['start'],'end':record['end'],'common':record['common_2021_start'],'curves':{k:[v[int(i)] for i in monthly] for k,v in record['curves'].items()}}
    for name,data in [('stock-results',rows),('annual-continuous-results',annual),('coverage',coverage),('trade-journal',trades),('stop-raises',raises),('cancellations',cancels)]:pd.DataFrame(data).to_csv(out/(name+'.csv'),index=False)
    frame=pd.DataFrame(rows);summary=[]
    for cohort,mask in [('common_2021_start',frame.common_2021_start),('later_available_history',~frame.common_2021_start)]:
        for mode,label in MODE_LABELS.items():
            group=frame[mask & (frame['mode']==mode)]
            if group.empty:continue
            for benchmark,key in [('same_stock','same_stock_gap_dollars'),('SPY','spy_gap_dollars'),('QQQ','qqq_gap_dollars')]:
                counts={v:sum(verdict(x)==v for x in group[key]) for v in ['better','same','worse']}
                if sum(counts.values())!=len(group):raise ValueError('Outcome counts do not sum to universe')
                summary.append({'cohort':cohort,'mode':mode,'benchmark':benchmark,'stocks':len(group),**counts,**{v+'_pct':100*n/len(group) for v,n in counts.items()},'mean_gap_account_pp':group[key].mean()/1000,'median_gap_account_pp':group[key].median()/1000,'p10_gap_account_pp':group[key].quantile(.1)/1000,'p90_gap_account_pp':group[key].quantile(.9)/1000,'mean_laggard_gap_account_pp':group.loc[group[key]<-.01,key].mean()/1000 if (group[key]<-.01).any() else None,'median_laggard_gap_account_pp':group.loc[group[key]<-.01,key].median()/1000 if (group[key]<-.01).any() else None,'mean_winner_gap_account_pp':group.loc[group[key]>.01,key].mean()/1000 if (group[key]>.01).any() else None,'mean_strategy_return_pct':group.return_pct.mean(),'median_strategy_return_pct':group.return_pct.median()})
    pd.DataFrame(summary).to_csv(out/'summary.csv',index=False)
    comparisons=[]
    af=pd.DataFrame(annual)
    for record in records:
        by={(r['mode'],r['year']):r for r in record['annual']}
        for mode in MODE_LABELS:
            suffix='_100' if mode=='TECHNICAL_FULL' else '_25'
            for year in range(2021,2027):
                row=by.get((mode,year))
                if not row:continue
                for benchmark,control in [('same_stock','HOLD_STOCK'),('SPY','HOLD_SPY'),('QQQ','HOLD_QQQ')]:
                    other=by[(control+suffix,year)];gap=row['return_pct']-other['return_pct']
                    comparisons.append({'ticker':record['ticker'],'mode':mode,'year':year,'benchmark':benchmark,'gap_pp':gap,'outcome':verdict(gap*1000),'partial_year':row['partial_year'],'common_2021_start':record['common_2021_start']})
    cf=pd.DataFrame(comparisons)
    cf.to_csv(out/'annual-comparisons.csv',index=False)
    years=[]
    for (mode,year,benchmark,common),group in cf.groupby(['mode','year','benchmark','common_2021_start']):
        counts={v:int((group.outcome==v).sum()) for v in ['better','same','worse']}
        years.append({'mode':mode,'year':int(year),'benchmark':benchmark,'cohort':'common_2021_start' if common else 'later_available_history','stocks':len(group),**counts,**{v+'_pct':100*n/len(group) for v,n in counts.items()},'mean_gap_pp':group.gap_pp.mean(),'median_gap_pp':group.gap_pp.median(),'includes_partial_year':bool(group.partial_year.any())})
    pd.DataFrame(years).to_csv(out/'annual-summary.csv',index=False)
    qa={'requested':len(manifest['requested']),'included':len(records),'excluded':len(coverage)-len(records),'common_start':sum(r['common_2021_start'] for r in records),'later_start':sum(not r['common_2021_start'] for r in records),'native_source_checkpoints':sum(len(r['source_checks']) for r in records),'reused_calls':sum(r['reused_calls'] for r in records),'recomputed_calls':sum(r['recomputed_calls'] for r in records),'changed_actions':sum(r['action_changes_from_prior_tape'] for r in records),'independent_holding_account_marks':sum(r['sessions']*6 for r in records),'paper_interpretation_not_actual_user_fills':True,'grok_independent_review':'pending acknowledgement/login; not represented as passed'}
    (out/'qa.json').write_text(json.dumps(qa,indent=2)+'\n')
    text=['# Audited app replay — results','',f"{qa['common_start']} common-start stocks; {qa['later_start']} later-start stocks; {qa['excluded']} explicit input exclusions.",'','Main period: January 4, 2021–November 5, 2026. 2026 is partial. Current-survivor universe; historical AI and original provider vintages are not reconstructed.','', 'APP_FIXED includes agreed numeric sizing, one-third trim once per position and break-even stop raises. Its $100,000 account has a $25,000 maximum stock sleeve. Same-stock/SPY/QQQ controls each begin with $25,000 invested and $75,000 cash. TECHNICAL_FULL is a separate 100%-capital control with fully invested benchmarks. Zero added costs, deposits, taxes and cash yield; ETF expenses stay embedded.','', '## Common-start counts','', '| Policy | Benchmark | Better | Same | Worse | Median gap (account pp) |','|---|---|---:|---:|---:|---:|']
    for r in summary:
        if r['cohort']=='common_2021_start':text.append(f"| {MODE_LABELS[r['mode']]} | {r['benchmark']} | {r['better']}/{r['stocks']} ({r['better_pct']:.1f}%) | {r['same']}/{r['stocks']} ({r['same_pct']:.1f}%) | {r['worse']}/{r['stocks']} ({r['worse_pct']:.1f}%) | {r['median_gap_account_pp']:+.2f} |")
    text+=['','These are retrospective results under explicit execution conventions, not actual user transactions or evidence that winners can be picked ahead of time. No new live strategy or trading rules are activated. Grok independent review remains pending until an acknowledgement and findings are recorded.']
    (out/'results.md').write_text('\n'.join(text)+'\n')
    figure=go.Figure();figure.update_layout(template='plotly_white',margin=dict(l=50,r=20,t=30,b=45),font=dict(family='Arial',color='#091a6a'),yaxis_title='Account value ($)',xaxis_title='Month-end marks; full daily evidence saved separately')
    plot=pio.to_html(figure,include_plotlyjs=True,full_html=False,div_id='chart')
    main=frame[(frame['mode']=='APP_FIXED') & frame.common_2021_start].sort_values('same_stock_gap_dollars',ascending=False)
    table=main[['ticker','final_value','same_stock_final_value','spy_final_value','qqq_final_value','return_pct','same_stock_gap_dollars','spy_gap_dollars','qqq_gap_dollars','max_drawdown_pct']].to_html(index=False,float_format=lambda x:f'{x:,.2f}',classes='results',border=0)
    options=''.join(f'<option>{t}</option>' for t in sorted(views))
    data=json.dumps(views,separators=(',',':')).replace('</','<\/');summ=json.dumps(summary,separators=(',',':'))
    html='''<!doctype html><html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Audited app replay</title><style>body{margin:0;background:#f5f7fc;color:#091a6a;font:15px Arial}main{max-width:1440px;margin:auto;padding:28px}h1{font-size:30px;margin:8px 0}p{line-height:1.5;color:#536587}.grid{display:grid;grid-template-columns:minmax(240px,1fr) minmax(0,2fr);gap:24px}aside,section{background:white;border:1px solid #dce3f0;border-radius:14px;padding:22px;min-width:0}label{display:block;font-weight:600;margin:18px 0 6px}select{width:100%;padding:12px;border:1px solid #cbd5e6;border-radius:8px;color:#091a6a;background:white}#chart{width:100%;min-height:440px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:13px}th,td{padding:11px;border-bottom:1px solid #e5eaf3;text-align:right;white-space:nowrap}th:first-child,td:first-child{text-align:left}.badge{font-size:12px;font-weight:700;letter-spacing:.05em}#stats{font-size:16px;line-height:1.8}.note{font-size:12px}@media(max-width:800px){.grid{grid-template-columns:1fr}main{padding:16px}}</style><main><div class="badge">RESEARCH · AUDITED ENGINE rules-2026.12-b</div><h1>Do the app’s instructions beat holding?</h1><p>Same stocks, dates and capital. Main history: January 4, 2021–November 5, 2026. No added fees, taxes, deposits or cash yield.</p><div class="grid"><aside><h2>Execution matters</h2><p>App instructions use the existing numeric sizing and declared one-third trim / break-even stop convention. This $100,000 test account caps the stock sleeve at $25,000. Its benchmarks start with the same $25,000 stock investment and $75,000 cash.</p><label for="policy">Policy</label><select id="policy"><option value="APP_FIXED">App instructions · fixed interpretation</option><option value="UNAMBIGUOUS_CONTROL">App sizing · unambiguous exits</option><option value="ENTRY_HOLD">App-sized entry, then hold</option><option value="TECHNICAL_FULL">Fully invested technical control</option></select><label for="stock">Stock</label><select id="stock">OPTIONS</select><div id="stats"></div><p class="note">The full-stock control and its benchmarks invest 100% of capital. Continuous annual results carry positions; changing the stock does not create a fresh-year experiment. Charts show month-end marks; daily balances, trade journals and exclusions are in the evidence files.</p></aside><section><h2 id="chart-title">Stock comparison</h2>PLOT</section></div><section style="margin-top:24px"><h2>Every common-start stock · app interpretation</h2><p>Gaps are dollars versus the named matched control, not annualized returns. All winners and laggards are retained.</p><div class="scroll">TABLE</div></section><p class="note">Current-survivor universe and revised provider prices. Discretionary conventions are not actual personal trades. Historical AI and original source availability cannot be reconstructed. Independent Grok review remains pending; this page does not imply that review passed.</p></main><script>const DATA=DATAJSON,SUMMARY=SUMMARYJSON;const money=x=>x.toLocaleString('en-US',{style:'currency',currency:'USD',maximumFractionDigits:0});function draw(){let t=document.getElementById('stock').value,m=document.getElementById('policy').value,d=DATA[t],suffix=m==='TECHNICAL_FULL'?'_100':'_25';let keys=[m,'HOLD_STOCK'+suffix,'HOLD_SPY'+suffix,'HOLD_QQQ'+suffix],names=[document.querySelector('#policy option:checked').textContent,t+' buy and hold','SPY','QQQ'],colors=['#2965ff','#536587','#f3a333','#8054c7'];let traces=keys.map((k,i)=>({x:d.dates,y:d.curves[k],name:names[i],mode:'lines',line:{color:colors[i],width:i>1?3.5:2.5,dash:i>1?'dot':'solid'}}));Plotly.react('chart',traces,{margin:{l:70,r:20,t:20,b:45},paper_bgcolor:'#fff',plot_bgcolor:'#fff',font:{color:'#091a6a'},yaxis:{title:'Account value ($)',tickprefix:'$',tickformat:',.0f'},legend:{orientation:'h',y:-.2}},{responsive:true,displaylogo:false});document.getElementById('chart-title').textContent=t+' · '+d.start+' to '+d.end;let cohort=d.common?'common_2021_start':'later_available_history',r=SUMMARY.find(x=>x.mode===m&&x.benchmark==='same_stock'&&x.cohort===cohort);document.getElementById('stats').innerHTML=r?'<p><strong>'+r.better+' of '+r.stocks+' stocks finished ahead</strong><br>'+r.better_pct.toFixed(1)+'% better · '+r.same_pct.toFixed(1)+'% same · '+r.worse_pct.toFixed(1)+'% worse<br>versus holding the same stock; '+(d.common?'common-start':'later-start')+' cohort.</p>':'';}document.getElementById('stock').value=DATA['AAPL']?'AAPL':Object.keys(DATA)[0];document.getElementById('stock').onchange=draw;document.getElementById('policy').onchange=draw;draw();</script></html>'''
    html=html.replace('OPTIONS',options).replace('PLOT',plot).replace('TABLE',table).replace('DATAJSON',data).replace('SUMMARYJSON',summ)
    (out/'dashboard.html').write_text(html)
    return qa
