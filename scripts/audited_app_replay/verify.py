"""Independent execution replay from saved fills, not the strategy planning code."""
import argparse,gzip,json,sys,hashlib,math
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
import validation_backtest as adapter


def verify_account(record,mode,nominal,seed=None):
    dates=record['dates'];bars=nominal.loc[dates];fills={};raises={}
    for event in record['fills'][mode]:fills.setdefault(event['execution_open'],[]).append(event)
    for event in record['raises'][mode]:raises.setdefault(event['effective_open'],[]).append(event)
    cash=100000.;shares=0.;avg=None;stop=None;trimmed=False;marks=0;previous=seed
    split_values=bars['Stock Splits'].to_numpy()
    for i,(day,row) in enumerate(zip(dates,bars.itertuples())):
        split=float(split_values[i]) or 1.
        op,close=float(row.Open),float(row.Close)
        shares*=split
        if avg is not None:avg/=split
        if stop is not None:stop/=split
        cash+=shares*float(row.Dividends)
        for event in fills.get(day,[]):
            if not event['decision_close']<day:raise ValueError('Same-bar or future decision fill')
            # Every saved order must fill the immediately following eligible sample session.
            if previous is not None and event['decision_close']!=previous:raise ValueError('Delayed/mismatched opening fill')
            if abs(event['price']-op)>1e-8:raise ValueError('Fill is not the observed next open')
            qty=event['shares'];amount=qty*op
            if abs(amount-event['notional'])>2e-6:raise ValueError('Share/notional mismatch')
            if event['side']=='buy':
                if amount>cash+2e-6:raise ValueError('Purchase creates money')
                if mode!='TECHNICAL_FULL' and (shares+qty)*op>25000.+2e-6:raise ValueError('App position cap exceeded on purchase')
                avg=((avg or 0.)*shares+amount)/(shares+qty);cash-=amount;shares+=qty
                if event['kind']=='entry':trimmed=False
            else:
                if qty>shares+1e-7:raise ValueError('Sold more shares than held')
                if event['kind']=='trim':
                    if trimmed or not math.isclose(qty,shares/3,rel_tol=1e-11,abs_tol=1e-8):raise ValueError('Partial trim convention mismatch')
                    trimmed=True
                cash+=amount;shares-=qty
                if abs(shares)<1e-10:shares=0.;avg=None;stop=None;trimmed=False
        trace=record['traces'][mode][i]
        for key,expected in [('cash',cash),('shares',shares),('average_entry',avg)]:
            actual=trace[key]
            if expected is None:
                if actual is not None:raise ValueError('Closed-position average not cleared')
            elif actual is None or not math.isclose(actual,expected,rel_tol=1e-11,abs_tol=2e-6):raise ValueError('Independent '+key+' mismatch')
        # Independently priced account; no end-of-sample liquidation is inserted.
        if not math.isclose(cash+shares*close,record['curves'][mode][i],rel_tol=1e-11,abs_tol=2e-6):raise ValueError('Independent equity mismatch')
        for event in raises.get(day,[]):
            if not event['decision_close']<day:raise ValueError('Stop changed at the signal close')
            if previous is not None and event['decision_close']!=previous:raise ValueError('Stop raise not effective next open')
            before=event['previous_stop'];after=event['new_stop']
            if after+1e-8<(before or 0):raise ValueError('Stop lowered')
            if avg is None or not math.isclose(after,max(before or 0,avg),rel_tol=1e-11,abs_tol=1e-8):raise ValueError('Unspecified stop level invented')
        for event in record['pending_final_close'].values():
            if event and event['decision_close']>dates[-1]:raise ValueError('Order from future date')
        if cash<-.000001 or shares<-.000001:raise ValueError('Negative assets')
        previous=day;marks+=1
    return marks


def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--data',type=Path,required=True);a=p.parse_args()
    manifest=json.loads((a.out/'manifest.json').read_text());assert manifest['status']=='complete'
    rows=[];total=0
    calendar=adapter.load_provider(a.data/'provider/SPY.csv').index
    for ticker in manifest['requested']:
        path=a.out/'stocks'/(ticker+'.json.gz');record=json.loads(gzip.decompress(path.read_bytes()))
        if record['status']!='included':continue
        nominal,_=adapter.prepare_frame(adapter.load_provider(a.data/'provider'/(ticker+'.csv')))
        for mode in record['fills']:
            seed=str(calendar[calendar.get_loc(pd.Timestamp(record['dates'][0]))-1].date())
            marks=verify_account(record,mode,nominal,seed=seed);total+=marks
            rows.append({'ticker':ticker,'mode':mode,'marks_verified':marks})
    report={'status':'passed','scope':'Independent saved-fill cash/share/equity reconstruction; not independent signal generation','account_paths':len(rows),'daily_account_marks':total,'checks':['next eligible open','capital conservation','purchase cap','split/dividend accounting','trim once and one-third shares','break-even stop raises','sample-end mark without liquidation'],'verifier_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'rows':rows}
    (a.out/'independent-execution-verification.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='rows'}))

if __name__=='__main__':main()
