import csv,zipfile,json,math,hashlib
from pathlib import Path
import argparse
args=argparse.ArgumentParser();args.add_argument('--sources',type=Path,required=True);opts=args.parse_args()
base=Path(__file__).resolve().parents[2];src=opts.sources;p=json.loads((base/'scripts/academic_screen/protocol.json').read_text());summary=base/'research_artifacts/academic-screen-v1/summary.json';result=json.loads(summary.read_text());audit=[]
for s in p['strategies']:
 z=zipfile.ZipFile(src/s['file']);lines=z.read(z.namelist()[0]).decode('utf-8-sig').splitlines();header=None;annual={}
 for i,l in enumerate(lines):
  row=next(csv.reader([l]))
  if row and len(row[0].strip())==4 and row[0].strip().isdigit() and len(row)>2:
   if header is None:
    header=[v.strip() for v in next(csv.reader([next(x for x in reversed(lines[:i]) if x.startswith(',') and s['column'] in x)]))]
   annual[int(row[0])]=float(row[header.index(s['column'])])/100
  elif annual:break
 max_gap=0
 for w in result['windows']:
  years=range(int(w['start'][:4]),int(w['end'][:4])+1);a=[annual[y] for y in years];got=w['results'][s['id']];compound=10000*math.prod(1+v for v in a);rel=abs(compound/got['ending_balance']-1);max_gap=max(max_gap,rel)
  # Annual source rounds to two percentage decimals; accumulated tolerance includes up to 62 yearly roundings.
  assert rel<.006,(s['id'],w['id'],rel)
  assert abs(sum(a)/len(a)*100-got['average_year_pct'])<.02
  for b,c in got['comparisons'].items():assert c['better']+c['same']+c['worse']==c['years']==len(a)
 audit.append({'strategy':s['id'],'annual_table_windows_checked':len(result['windows']),'max_compounded_relative_rounding_gap':max_gap})
receipt={'method':'Separate Python csv + math route; publisher annual value-weight table versus monthly pandas route. Source-definition review is separate. Annual rounding explains bounded terminal differences.','checks':audit,'summary_sha256':hashlib.sha256(summary.read_bytes()).hexdigest(),'grok_review':'requested; not yet received','raw_data_redistributed':False}
(base/'research_artifacts/academic-screen-v1/audit.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt,indent=2))
