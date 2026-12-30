"""Fetch the public source files listed in README.md into data/raw, then run fetch_data.py."""
import subprocess
from pathlib import Path

RAW = Path(__file__).parent / "data" / "raw"
GH = "https://raw.githubusercontent.com/"
SOURCES = {
    "hy_mirror_a.csv": GH + "csaladenes/eco-archive/3e2674491969a6e14f7e0a707f8e23861724e033/BAMLH0A0HYM2.csv",
    "hy_mirror_b.csv": GH + "maaurocp/Trading_Protocol/bf64e83fa4c2a6e72c37d3883476dc81bd9d2e31/data/raw/fred_BAMLH0A0HYM2.csv",
    "hy_mirror_c.csv": GH + "Vishnutejas-2005/DA_Project/6cf5b8b14fa6fd3b125110beab5b40433222c09f/BAMLH0A0HYM2.csv",
    "ism_mirror_2014.txt": GH + "joidegn/Masterarbeit/464847cdc93b9c41081767acd961c1d77cfc0702/data/FRED_selected/NAPM.csv",
    "ism_mirror_2025.csv": GH + "dhrunal13/TheReddestBulls/493abd5c020781b042e38feb7b9775629ac75e95/raw_data/Macroeconomic%20Factors/NAPM.csv",
    "ism_mirror_alt.csv": GH + "frrehm/ai_trading_wish/4a5b6ec200e5db42a13abeaddb071aa53238bd6c/data/ISM_PMI_Historical.csv",
    "ism_mirror_2026.csv": GH + "riverfjs/notification/431285040f235fd31fbb55ae7a31fe5b551d4891/data/macro/ism_pmi.csv",
    "ism_mirror_revised.csv": GH + "rektosaure/financial-dataset/dfe62370e97dd362d095c464551d319e1512ca36/macro-us/usa_pmi.csv",
    "ism_dbnomics.csv": "https://api.db.nomics.world/v22/series/ISM/pmi?observations=1&format=csv&limit=5",
    "fng.json": "https://api.alternative.me/fng/?limit=0",
}

if __name__ == "__main__":
    RAW.mkdir(parents=True, exist_ok=True)
    for name, url in SOURCES.items():
        if not (RAW / name).exists():
            subprocess.run(["curl", "-fsSL", "--max-time", "90", "-o", str(RAW / name), url], check=True)
    # The original run overlaid ISM's official 12-month table (Dec 2025-Nov 2026),
    # which matched ism_mirror_2026.csv exactly, so reuse those rows.
    official = RAW / "ism_official_12m.csv"
    if not official.exists():
        rows = (RAW / "ism_mirror_2026.csv").read_text().strip().splitlines()[-12:]
        official.write_text(",ism\n" + "\n".join(rows) + "\n")
