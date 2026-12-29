"""Local-only French source inputs; distribute aggregate statistics, never return rows."""
import argparse, hashlib, io, json, re, zipfile
from pathlib import Path
import numpy as np
import pandas as pd

def french(path):
    z=zipfile.ZipFile(path)
    lines=z.read(z.namelist()[0]).decode('utf-8-sig').splitlines()
    blocks=[]
    for i,line in enumerate(lines):
        if re.match(r'^\s*\d{6},',line) and not re.match(r'^\s*\d{6},',lines[i-1]):
            end=i
            while end<len(lines) and re.match(r'^\s*\d{6},',lines[end]): end+=1
            d=pd.read_csv(io.StringIO('\n'.join([lines[i-1]]+lines[i:end])),index_col=0)
            d.columns=d.columns.str.strip()
            d.index=pd.PeriodIndex(d.index.astype(str),freq='M')
            blocks.append(d.mask(d.isin([-99.99,-999]))/100)
    assert len(blocks)>=(1 if path.name.startswith('F-F_') else 2),'Missing monthly source blocks'
    return blocks[0]

def metrics(r):
    assert r.index.is_unique and r.notna().all() and (r>-1).all()
    assert r.index.equals(pd.period_range(r.index[0],r.index[-1],freq='M'))
    assert len(r)%12==0 and r.index[0].month==1 and r.index[-1].month==12
    w=np.r_[1.,np.cumprod(1+r.to_numpy())]
    a=(1+r).groupby(r.index.year).prod()-1
    scalar=10000.
    for v in r: scalar*=1+v
    assert np.isclose(scalar,10000*np.prod(1+a),rtol=1e-12)
    return {'ending_balance':float(scalar),'cagr_pct':float((w[-1]**(12/len(r))-1)*100),'average_year_pct':float(a.mean()*100),'median_year_pct':float(a.median()*100),'month_end_drawdown_pct':float((w/np.maximum.accumulate(w)-1).min()*100)},a

def compare(a,b):
    gap=(a-b)*100
    result={'years':len(gap),'better':int((gap>.01).sum()),'same':int((abs(gap)<=.01).sum()),'worse':int((gap<-.01).sum()),'mean_gap_pp':float(gap.mean()),'median_gap_pp':float(gap.median())}
    assert sum(result[k] for k in ('better','same','worse'))==result['years']
    return result

def run(sources,etfs,out):
    protocol=json.loads(Path(__file__).with_name('protocol.json').read_text())
    manifest=json.loads((sources/'manifest.json').read_text())
    for item in manifest:
        assert hashlib.sha256((sources/item['file']).read_bytes()).hexdigest()==item['sha256']
    series={s['id']:french(sources/s['file'])[s['column']] for s in protocol['strategies']}
    factors=french(sources/'F-F_Research_Data_Factors_CSV.zip')
    series['US_market']=factors['Mkt-RF']+factors['RF']
    for t in ['SPY','QQQ']:
        path=etfs/f'{t}.csv'
        frame=pd.read_csv(path,parse_dates=['Date']).set_index('Date')['Adj Close'].sort_index()
        r=frame.resample('ME').last().pct_change(fill_method=None);r.index=r.index.to_period('M');series[t]=r.dropna()
        manifest.append({'file':t+'.csv','source':'Archived actual fund adjusted closes; embedded expenses','sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    windows=[]
    for wid,start,end in protocol['windows']:
        dates=pd.period_range(f'{start}-01',f'{end}-12',freq='M')
        usable={k:r.reindex(dates) for k,r in series.items() if r.reindex(dates).notna().all()}
        rows={};annual={}
        for k,r in usable.items(): rows[k],annual[k]=metrics(r)
        for s in protocol['strategies']:
            k=s['id'];rows[k]['comparisons']={b:compare(annual[k],annual[b]) for b in ['US_market','SPY','QQQ'] if b in annual}
            if 'SPY' in annual and 'QQQ' in annual:
                rows[k]['years_ahead_of_both']=int(((annual[k]-annual['SPY']>.0001)&(annual[k]-annual['QQQ']>.0001)).sum())
        windows.append({'id':wid,'start':str(dates[0]),'end':str(dates[-1]),'results':rows})
    result={'study_id':protocol['study_id'],'research_only':True,'eligible_to_implement':False,'protocol':protocol,'source_manifest':manifest,'windows':windows,'audit':{'complete_months':True,'scalar_and_annual_compounding':True,'counts_reconcile':True,'raw_source_redistributed':False,'independent_review':'pending'}}
    out.mkdir(parents=True,exist_ok=True)
    (out/'summary.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    print(json.dumps(windows[-3:],indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--sources',type=Path,required=True);p.add_argument('--etfs',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args();run(a.sources,a.etfs,a.out)
