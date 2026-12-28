"""Concrete source demonstrations: defined sizing versus discretionary PM actions."""
import sys,json,hashlib
from pathlib import Path
R=Path(__file__).resolve().parents[2];W=R/'work';O=R/'outputs/app-historical-fidelity'
sys.path.insert(0,str(W/'trading-desk'))
from portfolio_context import portfolio_recommendation
from position_management import position_management_read
from research_protocol import execution_instruction
def main():
 sizes=[]
 for size in [None,'starter','normal','full']:
  r=portfolio_recommendation('EXAMPLE',{'action':'enter_now','price':100.,'entry':100.,'stop':95.,'entry_size':size},{},{},{},account_size=100000.,risk_per_trade=.01,max_position_pct=.25)
  sizes.append({'label':size,'suggested_account_weight_pct':r['suggested_weight_pct'],'incremental_account_weight_pct':r['incremental_weight_pct'],'reason':r['reason']})
 entry={'entry_price':100.,'stop_price':90.,'target1_price':120.}
 base={'price':125.,'ma20':110.,'ma50':105.,'ma200':95.,'rsi14':75.,'action':'enter_now'}
 examples=[]
 for label,state,holding,kind in [
  ('target_hit_extended',base,entry,'trim'),
  ('profitable_trend',{**base,'price':115.,'rsi14':55.},{**entry,'target1_price':150.},'raise_stop'),
  ('unambiguous_exit',{**base,'price':85.,'rsi14':30.},entry,'exit')]:
  advice=position_management_read(holding,state);contract=execution_instruction(kind)
  examples.append({'example':label,'synthetic_controlled_probe':True,'state':state,'holding':holding,'app_action':advice['action'],'app_summary':advice['summary'],'execution_without_extra_choices':contract})
 a=json.loads((O/'proxy_nvda.json').read_text());b=json.loads((O/'current_nvda.json').read_text());assert a['decision']==b['decision']
 evidence={'live_proxy_backend_decision_equal':True,'live_action':a['decision']['action'],'live_engine_version':a['decision']['engine_version'],'live_backend_revision':json.loads((O/'backend_health.json').read_text())['deployment_revision'],'sizing_examples':sizes,'position_examples':examples,'note':'Synthetic probes establish execution semantics, not historical returns or actual user behavior. Numeric sizing exists; discretionary trim fractions/new stops still require explicit choices.'}
 (O/'execution-contract-evidence.json').write_text(json.dumps(evidence,indent=2));print(json.dumps({'live_proxy_backend_decision_equal':True,'numeric_size_weights_pct':[r['suggested_account_weight_pct'] for r in sizes],'pm_actions':[r['app_action'] for r in examples],'unresolved_execution_fields':[r['execution_without_extra_choices']['missing'] for r in examples]}))
if __name__=='__main__':main()
