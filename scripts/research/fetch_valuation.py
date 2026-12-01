from pathlib import Path
import urllib.request,ssl,certifi
out=Path("outputs/valuation-rates-study");out.mkdir(parents=True,exist_ok=True)
for name in ["histimpl.xls","histretSP.xls","petime.xls"]:
 url="https://pages.stern.nyu.edu/~adamodar/pc/datasets/"+name
 (out/name).write_bytes(urllib.request.urlopen(url,context=ssl.create_default_context(cafile=certifi.where()),timeout=40).read())
 print("Saved",name)
