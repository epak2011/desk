"""Read-only public deployment/receipt evidence. No generation or private writes."""
import json,urllib.request,ssl,certifi
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
O=Path(__file__).resolve().parents[2]/'outputs/app-historical-fidelity'
TASKS=[('backend_health','https://trading-desk-api-ofxs.onrender.com/v1/health'),('backend_manifest','https://trading-desk-api-ofxs.onrender.com/v1/app-manifest'),('backend_aapl','https://trading-desk-api-ofxs.onrender.com/v1/decisions/AAPL'),('backend_nvda','https://trading-desk-api-ofxs.onrender.com/v1/decisions/NVDA'),('frontend_aapl','https://tradingdeskinvestments.lovable.app/api/public/td/v1/decisions/AAPL')]
def get(task):
 name,url=task
 try:
  req=urllib.request.Request(url,headers={'User-Agent':'TradingDeskReadOnlyParityAudit/1.0'})
  with urllib.request.urlopen(req,timeout=35,context=ssl.create_default_context(cafile=certifi.where())) as r:
   content=r.read();kind=r.headers.get('Content-Type','');status=r.status
  if 'json' not in kind:return dict(name=name,status=status,kind=kind,not_json=True)
  data=json.loads(content);(O/(name+'.json')).write_text(json.dumps(data,indent=2))
  out=dict(name=name,status=status,keys=list(data))
  if name=='backend_health':out.update({k:data.get(k) for k in ['deployment_revision','engine_version','rule_engine_version','status']})
  if 'decision' in data:
   d=data['decision'];out['decision']={k:d.get(k) for k in ['action','entry_size','engine_version','captured_at','receipt_id','source']}
  return out
 except Exception as e:return dict(name=name,error=type(e).__name__+': '+str(e)[:160])
if __name__=='__main__':
 with ThreadPoolExecutor(max_workers=5) as pool:out=list(pool.map(get,TASKS))
 (O/'public-probe-status.json').write_text(json.dumps(out,indent=2));print(json.dumps(out))
