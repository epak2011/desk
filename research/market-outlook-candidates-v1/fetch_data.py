"""Download free public data and assemble data/*.csv. Archived copies in data/raw are listed in SOURCES.md."""
import io, json, subprocess
from pathlib import Path
import pandas as pd

D = Path(__file__).parent / "data"
RAW = D / "raw"
END = "2026-12-29"


def get(url):
    return subprocess.run(["curl", "-fsSL", "--max-time", "90", url], check=True, capture_output=True).stdout


def read(path, **kw):
    df = pd.read_csv(path, **kw)
    s = pd.Series(pd.to_numeric(df.iloc[:, 1], errors="coerce").values, index=pd.to_datetime(df.iloc[:, 0]))
    return s.dropna().sort_index()


def fred(code):
    p = RAW / f"{code}.csv"
    if not p.exists():
        p.write_bytes(get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={code}"))
    return read(p)[:END]


def monthly(s):
    s = s.copy(); s.index = s.index.to_period("M").to_timestamp(); return s


def compare(a, b, side=False):
    j = pd.concat([a, b], axis=1, join="inner").dropna()
    d = (j.iloc[:, 0] - j.iloc[:, 1]).abs()
    out = {"overlap": len(j), "first": str(j.index[0].date()), "last": str(j.index[-1].date()),
           "max_abs_diff": round(float(d.max()), 3), "mean_abs_diff": round(float(d.mean()), 3)}
    if side:
        out["months_on_opposite_sides_of_50"] = int(((j.iloc[:, 0] < 50) != (j.iloc[:, 1] < 50)).sum())
    return out


def main():
    px = D / "prices.csv"
    if not px.exists():
        import yfinance as yf
        f = yf.download(["SPY", "^VIX", "RSP"], start="1996-01-01", end="2026-12-30", auto_adjust=True, progress=False)["Close"]
        f.round(4).to_csv(px)
    checks = {}
    hy_now = fred("BAMLH0A0HYM2")
    a, b, c = (read(RAW / f"hy_mirror_{k}.csv") for k in "abc")
    checks["hy_mirror_c_vs_fred"] = compare(c, hy_now)
    checks["hy_mirror_c_vs_a"] = compare(c, a)
    checks["hy_mirror_c_vs_b"] = compare(c, b)
    hy = hy_now.combine_first(c)[:END]
    ism = monthly(read(RAW / "ism_mirror_2026.csv"))
    old = monthly(read(RAW / "ism_mirror_2014.txt", sep=r"\s+", header=None))
    m25 = monthly(read(RAW / "ism_mirror_2025.csv"))
    df = pd.read_csv(RAW / "ism_mirror_alt.csv")
    first = monthly(pd.Series(df.iloc[:, 1].values, index=pd.to_datetime(df.iloc[:, 0], format="%d/%m/%Y")))
    rev = monthly(read(RAW / "ism_mirror_revised.csv"))
    dbn = monthly(read(RAW / "ism_dbnomics.csv")); dbn = dbn[dbn > 25]
    off = monthly(read(RAW / "ism_official_12m.csv"))
    for k, v in dict(official_12m=off, dbnomics=dbn, mirror_2014=old, mirror_2025=m25, mirror_alt=first, mirror_revised=rev).items():
        checks[f"ism_vs_{k}"] = compare(ism["1996":], v, side=True)
    ism = off.combine_first(ism)
    rows = json.loads((RAW / "fng.json").read_text())["data"]
    fng = pd.Series({pd.to_datetime(int(r["timestamp"]), unit="s"): int(r["value"]) for r in rows}).sort_index()[:END]
    daily = pd.DataFrame({"hy": hy, "curve": fred("T10Y2Y"), "tbill": fred("DTB3")})["1996":]
    daily.to_csv(D / "daily_macro.csv", index_label="date")
    ism["1996":].to_csv(D / "ism.csv", header=["ism"], index_label="month")
    ism.combine_first(rev).where(~ism.index.isin(rev.index), rev)["1996":].to_csv(D / "ism_alt.csv", header=["ism"], index_label="month")
    fng.to_csv(D / "fear_greed.csv", header=["fg"], index_label="date")
    (D / "cross_checks.json").write_text(json.dumps(checks, indent=1))
    print(json.dumps(checks, indent=1))


if __name__ == "__main__":
    main()
