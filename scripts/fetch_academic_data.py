"""Download observed, author-published research data; no paid providers."""
from pathlib import Path
import urllib.request,ssl,certifi,hashlib,json
ROOT=Path(__file__).resolve().parents[4]/'outputs/academic-stock-research/sources';ROOT.mkdir(parents=True,exist_ok=True)
FRENCH='https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/'
SOURCES={name:FRENCH+name for name in ['10_Portfolios_Prior_12_2_CSV.zip','Portfolios_Formed_on_BE-ME_CSV.zip','Portfolios_Formed_on_OP_CSV.zip','Portfolios_Formed_on_INV_CSV.zip','6_Portfolios_2x3_CSV.zip','F-F_Research_Data_Factors_CSV.zip']}
SOURCES['Quality-Minus-Junk-10-QualitySorted-Portfolios-Monthly.xlsx']='https://www.aqr.com/-/media/AQR/Documents/Insights/Data-Sets/Quality-Minus-Junk-10-QualitySorted-Portfolios-Monthly.xlsx'
SOURCES['Quality-Minus-Junk-Factors-Monthly.xlsx']='https://www.aqr.com/-/media/AQR/Documents/Insights/Data-Sets/Quality-Minus-Junk-Factors-Monthly.xlsx'
SOURCES['BuffettsAlpha.pdf']='https://docs.lhpedersen.com/BuffettsAlpha.pdf'
def main():
 manifest=[];ctx=ssl.create_default_context(cafile=certifi.where())
 for name,url in SOURCES.items():
  try:
   raw=urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'TradingDeskResearch/1.0 (academic replication)'}),context=ctx,timeout=45).read()
   (ROOT/name).write_bytes(raw);manifest.append({'file':name,'url':url,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)});print(name,len(raw),flush=True)
  except Exception as exc:print(name,type(exc).__name__,str(exc),flush=True)
 (ROOT/'download-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
if __name__=='__main__':main()
