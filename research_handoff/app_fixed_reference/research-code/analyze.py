"""Stream the app-faithful papers; preserve every stock, cohort and qualified-context failure."""
import json,hashlib,collections,csv
from pathlib import Path
import numpy as np,pandas as pd
R=Path(__file__).resolve().parents[2];O=R/'outputs/app-historical-fidelity'
ALIASES={'GOOG':'ALPHABET','GOOGL':'ALPHABET','FOX':'FOX','FOXA':'FOX','NWS':'NEWS','NWSA':'NEWS'}
def table(d):
 return '| '+' | '.join(d.columns)+' |\n| '+' | '.join(['---']*len(d.columns))+' |\n'+'\n'.join('| '+' | '.join('—' if pd.isna(v) else f'{v:.2f}' if isinstance(v,float) else str(v) for v in r)+' |' for r in d.itertuples(index=False,name=None))
def stats(g):
 d=g.gap_vs_hold_account_pp
 return pd.Series({'stocks':g.ticker.nunique(),'cases':len(g),'mean_gap_account_pp':d.mean(),'median_gap_account_pp':d.median(),'mean_gap_stock_budget_pp':d.mean()*4,'median_gap_stock_budget_pp':d.median()*4,'better':int((d>1e-8).sum()),'same':int((d.abs()<=1e-8).sum()),'worse':int((d< -1e-8).sum()),'better_pct':(d>1e-8).mean()*100,'same_pct':(d.abs()<=1e-8).mean()*100,'worse_pct':(d< -1e-8).mean()*100,'mean_return_pct':g.return_pct.mean(),'mean_drawdown_pct':g.max_drawdown_pct.mean() if 'max_drawdown_pct' in g else np.nan})
def main():
 paths=sorted((O/'replays-app50').glob('*.json'));assert len(paths)==504
 full=[];calendar=[];annual=[];alltrades=[];allraises=[];allcancel=[];coverage=[];source=[];diff=[];advice_counts=collections.Counter();qa={'primary_independent_holding_marks':0,'annual_independent_holding_marks':0,'unchanged200bar_common_account_checks':0,'full_original_source_state_checks':0};influence=[];ret=[]
 for p in paths:
  s=json.loads(p.read_text());t=s['ticker'];m=json.loads((O/'stocks-app50'/f'{t}.json').read_text());coverage.append({'ticker':t,'status':s['status'],'reason':s.get('reason') if s['status']!='included' else None,'app50_first_signal':m.get('first'),'added_early_sessions':m.get('added_early_sessions',0)})
  if s['status']!='included':continue
  qa['primary_independent_holding_marks']+=s['independent_holding_marks'];qa['annual_independent_holding_marks']+=s['annual_independent_holding_marks'];qa['full_original_source_state_checks']+=len(m.get('original_source_full_state_checks',[]))
  fs=[r for r in s['rows'] if not r.get('period')];full+=fs;calendar+=[r for r in s['rows'] if r.get('period')];annual+=s['annual_rows'];alltrades+=s['trades'];allraises+=s['raises'];allcancel+=s['cancels']
  for a in s['advice']:advice_counts[(a['mode'],a['holding_action'])]+=1
  source.append({'ticker':t,'sessions':m['sessions'],'actionable_missing_display_size':m.get('actionable_missing_entry_size',0),'source_checks':len(m.get('original_source_full_state_checks',[])),'contract_mismatched_dates':len(s['worker_consistency']),'added_early_sessions':m.get('added_early_sessions',0)})
  diff.extend(dict(ticker=t,**v) for v in m.get('prior_research_differences',[]))
  oldpath=O/'replays'/f'{t}.json'
  if oldpath.exists():
   old=json.loads(oldpath.read_text());refs={(v['cash_model'],v['mode']):v for v in old.get('rows',[]) if not v.get('period')}
   for r in fs:
    ref=refs.get((r['cash_model'],r['mode']))
    if ref and ref['start']==r['start'] and ref['end']==r['end']:
     assert abs(ref['return_pct']-r['return_pct'])<2e-6,(t,'unchanged date coverage regression');qa['unchanged200bar_common_account_checks']+=1
  by={(r['cash_model'],r['mode']):r for r in fs}
  for cm in ['lagged_yield','zero_yield']:
   app=by[cm,'APP_FIXED'];entry=by[cm,'ENTRY_HOLD'];control=by[cm,'UNAMBIGUOUS_CONTROL'];holding=by[cm,'HOLD_ALLOWED']
   initial=entry['return_pct']-holding['return_pct'];management=app['return_pct']-entry['return_pct'];assert abs(initial+management-app['gap_vs_hold_account_pp'])<1e-8
   b=[v for v in s['trades'] if v['cash_model']==cm and v['mode']=='APP_FIXED' and v['side']=='buy'];ret.append({'ticker':t,'cash_model':cm,'start':app['start'],'end':app['end'],'common_2021_start':app['common_2021_start'],'gap_account_pp':app['gap_vs_hold_account_pp'],'gap_stock_budget_pp':4*app['gap_vs_hold_account_pp'],'initial_wait_and_size_effect_account_pp':initial,'post_first_buy_management_effect_account_pp':management,'discretionary_convention_effect_account_pp':app['return_pct']-control['return_pct'],'never_bought':not bool(b),'first_buy':b[0]['execution_open'] if b else None,'trims':app['trims'],'stop_raises':app['stop_raises'],'drawdown_pct':app['max_drawdown_pct'],'mean_invested_pct':app['mean_invested_pct']})
 f=pd.DataFrame(full);c=pd.DataFrame(calendar);a=pd.DataFrame(annual);r=pd.DataFrame(ret);d=pd.DataFrame(diff)
 for name,data in [('full-path-results',f),('continuous-calendar-year-results',c),('annual-reset-results',a),('trades',pd.DataFrame(alltrades)),('stop-raises',pd.DataFrame(allraises)),('cancellations',pd.DataFrame(allcancel)),('coverage',pd.DataFrame(coverage)),('source-coverage-summary',pd.DataFrame(source)),('prior-research-signal-differences',d),('per-stock-effects',r)]:data.to_csv(O/(name+'.csv'),index=False)
 pd.DataFrame([{'mode':m,'holding_action':act,'stock_closes':n} for (m,act),n in advice_counts.items()]).to_csv(O/'holding-advice-counts.csv',index=False)
 summ=f.groupby(['cash_model','mode']).apply(stats,include_groups=False).reset_index();summ['cohort']='full_available_varying_start'
 common=f[f.common_2021_start].groupby(['cash_model','mode']).apply(stats,include_groups=False).reset_index();common['cohort']='common_2021_start';summ=pd.concat([summ,common],ignore_index=True);summ.to_csv(O/'policy-summary.csv',index=False)
 annual_summary=a.groupby(['cash_model','year']).agg(stocks=('ticker','nunique'),mean_gap_account_pp=('gap_vs_hold_account_pp','mean'),median_gap_account_pp=('gap_vs_hold_account_pp','median'),mean_gap_stock_budget_pp=('gap_normalized_stock_budget_pp','mean'),better_pct=('gap_vs_hold_account_pp',lambda x:(x>1e-8).mean()*100),same_pct=('gap_vs_hold_account_pp',lambda x:(x.abs()<=1e-8).mean()*100),worse_pct=('gap_vs_hold_account_pp',lambda x:(x< -1e-8).mean()*100)).reset_index();annual_summary.to_csv(O/'annual-reset-summary.csv',index=False)
 repeat=a.groupby(['ticker','cash_model']).agg(annual_cases=('year','size'),mean_annual_gap_account_pp=('gap_vs_hold_account_pp','mean'),median_annual_gap_account_pp=('gap_vs_hold_account_pp','median'),positive_annual_cases=('gap_vs_hold_account_pp',lambda x:int((x>1e-8).sum()))).reset_index();repeat.to_csv(O/'per-stock-repeatability.csv',index=False)
 winner=r.merge(repeat,on=['ticker','cash_model'],how='left').sort_values(['cash_model','gap_account_pp'],ascending=[True,False]);winner.to_csv(O/'all-winners-and-losers.csv',index=False)
 # Registered context descriptions and issuer/time transfer; no first-buy feature leakage.
 a['issuer']=a.ticker.map(lambda t:ALIASES.get(t,t));a['fold']=a.issuer.map(lambda s:int(hashlib.sha256(s.encode()).hexdigest(),16)%5)
 families=['entry_action','structural_state','benchmark_regime','trend_leadership'];contexts=[];choices=[];trainlog=[]
 for family in families:
  g=a.groupby(['cash_model','year',family]).agg(stocks=('ticker','nunique'),mean_gap_account_pp=('gap_vs_hold_account_pp','mean'),median_gap_account_pp=('gap_vs_hold_account_pp','median'),better_pct=('gap_vs_hold_account_pp',lambda s:(s>1e-8).mean()*100)).reset_index().rename(columns={family:'cell'});g['family']=family;contexts.append(g)
  for fold in range(5):
   train=a[(a.year==2021)&a.cash_model.eq('lagged_yield')&(a.fold!=fold)]
   groups=train.groupby(family).agg(issuers=('issuer','nunique'),training_mean_gap_pp=('gap_vs_hold_account_pp','mean'),training_median_gap_pp=('gap_vs_hold_account_pp','median'))
   qualified=groups[(groups.issuers>=50)&(groups.training_mean_gap_pp>0)&(groups.training_median_gap_pp>0)].index
   for cell,v in groups.iterrows():trainlog.append({'family':family,'heldout_fold':fold,'cell':cell,'qualified':cell in qualified,**v.to_dict(),'training_last_end':train.end.max()})
   for _,test in a[(a.year>=2023)&(a.fold==fold)].iterrows():
    assert test.feature_cutoff<test.start and train.end.max()<test.feature_cutoff
    use=test[family] in qualified;choices.append({'ticker':test.ticker,'issuer':test.issuer,'year':test.year,'cash_model':test.cash_model,'family':family,'cell':test[family],'fold':fold,'use_app':bool(use),'gap_account_pp':test.gap_vs_hold_account_pp if use else 0.,'unfiltered_app_gap_pp':test.gap_vs_hold_account_pp})
 context=pd.concat(contexts,ignore_index=True);context.to_csv(O/'all-source-context-results.csv',index=False);pd.DataFrame(trainlog).to_csv(O/'context-early-training-cells.csv',index=False);choice=pd.DataFrame(choices);choice.to_csv(O/'context-later-choices.csv',index=False)
 transfer=choice.groupby(['cash_model','family']).agg(cases=('ticker','size'),app_selections=('use_app','sum'),mean_gap_account_pp=('gap_account_pp','mean'),median_gap_account_pp=('gap_account_pp','median'),positive_cases=('gap_account_pp',lambda s:int((s>1e-8).sum()))).reset_index();transfer['selection_pct']=transfer.app_selections/transfer.cases*100;transfer.to_csv(O/'context-later-transfer-summary.csv',index=False)
 # Aggregated call quality retains stock/year baselines, not naive positive-return hit rate.
 er=[];qualitychecks=0
 files=list((O/'entry-outcome-summaries').glob('*.json'));assert len(files)==501
 for p in files:
  z=json.loads(p.read_text());er+=z['rows'];qualitychecks+=z['independent_wallet_checks']
 e=pd.DataFrame(er);e.to_csv(O/'entry-quality-by-stock-action-year.csv',index=False)
 es=e.groupby(['horizon','year','action']).agg(stocks=('ticker','nunique'),dated_calls=('observations','sum'),mean_return_pct=('mean_return_pct','mean'),mean_stock_year_base_pct=('base_mean_return_pct','mean'),excess_over_stock_year_base_pp=('excess_over_stock_year_base_pp','mean'),positive_pct=('positive_pct','mean'),positive_frequency_lift_pp=('positive_frequency_lift_pp','mean')).reset_index();es.to_csv(O/'entry-quality-summary.csv',index=False)
 # Per-stock leave-one-out on common-start primary, conditional sample only.
 main=r[r.cash_model.eq('lagged_yield')&r.common_2021_start]
 for t in main.ticker:influence.append({'omitted_stock':t,'mean_remaining_gap_account_pp':main[main.ticker!=t].gap_account_pp.mean()})
 pd.DataFrame(influence).to_csv(O/'leave-one-stock-out.csv',index=False)
 qa.update(requested_equity_lines=504,valid_app50_histories=int((pd.DataFrame(coverage).status=='included').sum()),main_common_start_stocks=len(main),historical_source_closes=sum(v['sessions'] for v in source),added_early_source_closes=sum(v['added_early_sessions'] for v in source),stocks_with_early_coverage_added=sum(v['added_early_sessions']>0 for v in source),entry_quality_independent_wallet_checks=qualitychecks,prior_research_action_differences=int((d.previous_action!=d.deployed_action).sum()) if len(d) else 0,paper_interpretation_not_actual_user_fills=True)
 (O/'analysis-qa.json').write_text(json.dumps(qa,indent=2))
 primary=common[common.cash_model.eq('lagged_yield')].copy()
 text='''## What this test is, and what it is not

Current deployed hosted-app source applied to historical daily data, with the user's stated instruction-following behavior represented by the explicitly frozen paper convention. This is not literal historical app receipts or the user's actual trades/settings. Discretionary trim amounts/new stops are not uniquely specified in the app; the test uses one-third trims once per position and break-even protection. No production changes.

The app actually begins computing at50observations, not the earlier research's roughly200. The expanded source tape preserves MA200fallback-to-current-price before200bars instead of fabricating a long average. Source code and live website/backend receipt route were verified. Complete original-source/Pandas checkpoints are checked against acceleration. Deployed relative-strength behavior is preserved, rather than silently using the date-aligned research repair.

## Main2021–2026 common-start result

'''+table(primary[['mode','stocks','mean_return_pct','mean_gap_account_pp','median_gap_account_pp','better_pct','same_pct','worse_pct','mean_drawdown_pct']])+'''

Benchmark invests the SAME allowed25%stock budget at the first open, with75%cash. Account gaps are percentage points of the$100,000account. Multiply by4for percentage points relative to the original$25,000stock budget; that is not a different strategy or an annualized return. Source sizing uses account/risk/cap defaults, not guessed actual personal settings. Full-available histories with later starts are separately attached.

## Annual fresh-account checks — primary app convention

'''+table(annual_summary[annual_summary.cash_model.eq('lagged_yield')])+'''

These are252-session resets. Continuous calendar marks of the original full book are separate. The partial2026tail is not a complete calendar-year result.

## Individual winners and repeatability

'''+table(winner[winner.cash_model.eq('lagged_yield')][['ticker','start','gap_stock_budget_pp','initial_wait_and_size_effect_account_pp','post_first_buy_management_effect_account_pp','discretionary_convention_effect_account_pp','never_bought','annual_cases','positive_annual_cases','mean_annual_gap_account_pp']].head(15))+'''

All winners AND losers are retained. Later-start or short-history wins are not directly comparable with a common2021start. A full-path winner does not establish that the stock is permanently suited to the rules. First-entry effect includes the initial sizing difference; post-first-buy management includes adds, partial profits, exits and reentry. Those two effects reconcile to the full account gap. The discretionary-convention contrast is a separate control, not another additive component.

## Could an initial app context identify usefulness beforehand?

'''+table(transfer[transfer.cash_model.eq('lagged_yield')])+'''

Exploratory only: completed2021annual outcomes select fixed cells using other issuer folds, positive mean AND median and>=50issuers;2023–2025test inception contexts are known BEFORE each account starts.2022is not sneaked into the training labels across the cutoff. Four fixed context families are all reported; none substitutes for the primary app replay. All history was previously inspected and survivor bias remains. Zero qualified/selected cells is not proof of an adaptive edge by matching holding.

## Entry-call quality is a different question

Every actual app action is also scored at21/63/252sessions from next open, using exact split-normalized prices and cash dividends. Comparisons are against the same stock/year's ALL mature-date base rate, not a naive positive-return percentage. These directional outcomes do not include discretionary position management or prove a buy-now signal is a complete strategy. All dates, missed horizons, unfavorable actions and cases remain visible.

## Limits

Recent S&P500proxy membership, omitted delisted history, revised provider prices, and simplified corporate actions constrain inference. HOLXmissing data, HUBBcorrupt OHLC and VYLR26bars remain excluded. FDXF/HONAare included when actual50-bar eligibility is met. No personal historical holdings/edits, original input vintages, or intraday app refresh decisions are fabricated. Next-open/gap-contingent execution is hypothetical. All fees/slippage/taxes are zero. Numeric execution conventions and source eligibility/API-normalization fixes are versioned openly; earlier research artifacts are preserved.
'''
 (O/'results.md').write_text(text);print(json.dumps(qa));print(primary[['mode','stocks','mean_gap_account_pp','median_gap_account_pp','better_pct','same_pct','worse_pct']].to_string(index=False));print(transfer[transfer.cash_model.eq('lagged_yield')].to_string(index=False))
if __name__=='__main__':main()
