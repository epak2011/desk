"""Immutable Damodaran-inspired research evidence; never a production signal."""
from pathlib import Path
from functools import lru_cache
import copy,gzip,hashlib,json
from strategy_research import ResearchUnavailable
ROOT=Path(__file__).parent/'research_artifacts'
@lru_cache(maxsize=1)
def _saved():
 try:
  raw=(ROOT/'valuation-v1.json.gz').read_bytes();m=json.loads((ROOT/'valuation-v1.manifest.json').read_text())
  if hashlib.sha256(raw).hexdigest()!=m['sha256']:raise ValueError('digest')
  d=json.loads(gzip.decompress(raw))
  if d['study_id']!='valuation_rates_v1' or d['research_only'] is not True or d['eligible_to_implement'] is not False or len(d['ledger'])!=45:raise ValueError('contract')
  for r in d['ledger']:
   if r['training_last']>=r['year'] or r['return_year']!=r['year']+1:raise ValueError('timing')
  for r in d['summaries']:
   if r['better']+r['same']+r['worse']!=r['years']:raise ValueError('counts')
  d['artifact_sha256']=m['sha256'];return d
 except (OSError,ValueError,KeyError,TypeError,EOFError) as exc:raise ResearchUnavailable('The saved valuation and rates study is unavailable.') from exc
def snapshot():return copy.deepcopy(_saved())
def render(st):
 st.header('Valuation and interest rates')
 try:d=snapshot()
 except ResearchUnavailable as exc:st.error(str(exc));return
 st.caption('Damodaran-inspired annual index proxy. Past-only fits; 1981–2025 outcomes. Not an exact ETF execution replay.')
 st.warning(d['source_audit']['note'])
 st.dataframe([r for r in d['summaries'] if r['period']=='full'],hide_index=True)
 st.warning('The regression describes valuation, not proof of a timing edge. This prespecified annual sign rule did not beat holding. Archived input vintages remain unverified.')
