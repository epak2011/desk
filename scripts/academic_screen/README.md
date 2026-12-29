# Reproduce the research-only screen

Download the files named in protocol.json from the French Data Library into a LOCAL directory. Create manifest.json with file/url/sha256 records. Add F-F_Research_Data_Factors_CSV.zip. Do not commit or redistribute those files. Provide local SPY.csv and QQQ.csv adjusted-close histories with Date and Adj Close columns, including December preceding the first scored year. Source hashes in the saved summary identify the exact archived vintages.

Run from repository root:

```sh
python scripts/academic_screen/run.py --sources /local/french --etfs /local/etfs --out research_artifacts/academic-screen-v1
python scripts/academic_screen/audit.py --sources /local/french
python -m unittest discover -s scripts/academic_screen -p 'test_screen.py'
```

The first command writes only aggregate summary statistics. The second separately parses the publisher's annual tables without pandas, validating all six windows for each strategy. Pending external review is explicitly retained. Published provider histories are revised; later downloads are not guaranteed to reproduce saved hashes.
