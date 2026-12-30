# Market Outlook candidate comparison

Offline study run on 2026-12-30 for independent review. Research only; no production code changes. `PROTOCOL.md` is kept byte-for-byte so its hash still verifies.

- `PROTOCOL.md`: candidates and pass criteria, fixed before results. `protocol.sha256` holds its hash and time.
- `run.py`: the pre-registered comparison. Writes `results/results.json` and `results/summary.csv`.
- `exploratory.py`: checks added after seeing results. Writes `results/exploratory.json`. These do not change verdicts.
- `engine_reference.py`: copy of the production scoring function. `run.py` confirms its baseline matches on every session.
- `download_sources.py` and `fetch_data.py`: rebuild `data/*.csv`.

```
python download_sources.py
python fetch_data.py
PYTHONDONTWRITEBYTECODE=1 python run.py
PYTHONDONTWRITEBYTECODE=1 python exploratory.py
```

Needs pandas, numpy, yfinance and curl. Fresh Yahoo downloads can shift results slightly.

## Data

All free. The input series are not redistributed in this repository. `data/SHA256SUMS` records the files used.

| Input | Source |
| --- | --- |
| SPY, RSP, VIX | Yahoo Finance adjusted closes, 1996 to 2026-12-29 |
| Yield curve, T-bill | FRED `T10Y2Y`, `DTB3` |
| Fear & Greed | alternative.me, from February 2018 |
| High-yield spread from 2023-12-31 | FRED `BAMLH0A0HYM2` |
| High-yield spread before that | Archived FRED copy `hy_mirror_c` ([source](https://github.com/Vishnutejas-2005/DA_Project/blob/6cf5b8b14fa6fd3b125110beab5b40433222c09f/BAMLH0A0HYM2.csv)). Identical to FRED on 577 overlapping days and to two other copies ([a](https://github.com/csaladenes/eco-archive/blob/3e2674491969a6e14f7e0a707f8e23861724e033/BAMLH0A0HYM2.csv), [b](https://github.com/maaurocp/Trading_Protocol/blob/bf64e83fa4c2a6e72c37d3883476dc81bd9d2e31/data/raw/fred_BAMLH0A0HYM2.csv)). |
| ISM manufacturing | [Public compilation](https://github.com/riverfjs/notification/blob/431285040f235fd31fbb55ae7a31fe5b551d4891/data/macro/ism_pmi.csv), with the latest 12 months from ISM's November 2026 report. |

ISM cross-checks are in `data/cross_checks.json`. The copies are [DBnomics](https://db.nomics.world/ISM/pmi) (its last four values are corrupt and were dropped), [2014](https://github.com/joidegn/Masterarbeit/blob/464847cdc93b9c41081767acd961c1d77cfc0702/data/FRED_selected/NAPM.csv), [2025](https://github.com/dhrunal13/TheReddestBulls/blob/493abd5c020781b042e38feb7b9775629ac75e95/raw_data/Macroeconomic%20Factors/NAPM.csv), [alternate](https://github.com/frrehm/ai_trading_wish/blob/4a5b6ec200e5db42a13abeaddb071aa53238bd6c/data/ISM_PMI_Historical.csv), and [revised](https://github.com/rektosaure/financial-dataset/blob/dfe62370e97dd362d095c464551d319e1512ca36/macro-us/usa_pmi.csv), which `ism_alt.csv` uses. Copies disagree on which side of 50 a month falls in at most 7 months. No point-in-time ISM history was available.

## Notes on reading results

- `delay_protect` and `delay_reenter` are annualized points of return on days the candidate holds more or less exposure. Positive means the candidate gained. They include trading costs.
- The holdout contains one "Add weakness" day in February 2018, when Fear & Greed had just started.
- `no_sentiment` and `breadth` start their simulation at the first day of their window, so their baseline differs slightly from the full-run baseline.
- The 2024–26 stance shares with ISM fixed at 52 reproduce the earlier diagnostic (48%, 32%, 20%).
