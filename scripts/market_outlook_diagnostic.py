"""Descriptive sensitivity diagnostic for the Market Outlook rules.

Research only. Calls the production scoring functions on historical closes and
writes aggregate tables. It changes no rule and is not a validation of the full
policy: ISM is held constant. See research/market-outlook-diagnostic-v1/README.md.

    python scripts/market_outlook_diagnostic.py --cache /tmp/outlook-cache
"""
import argparse
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import crypto_regime  # noqa: E402
import worker  # noqa: E402

OUT = ROOT / "research" / "market-outlook-diagnostic-v1"
END = "2026-12-29"  # Last completed session when the diagnostic was frozen.
TICKERS = ["SPY", "^VIX", "BTC-USD"]
FRED = ["BAMLH0A0HYM2", "T10Y2Y", "UNRATE", "SAHMREALTIME"]
ISM_CONSTANT = 52.0


def _get(url):
    return subprocess.run(["curl", "-fsSL", "--max-time", "60", url], check=True, capture_output=True).stdout


def load(cache):
    cache.mkdir(parents=True, exist_ok=True)
    prices = cache / "prices.csv"
    if not prices.exists():
        import yfinance as yf
        stop = (pd.Timestamp(END) + pd.Timedelta(days=1)).date().isoformat()
        frame = yf.download(TICKERS, start="2010-01-01", end=stop, auto_adjust=True, progress=False)["Close"]
        frame.to_csv(prices)
    for series in FRED:
        path = cache / f"{series}.csv"
        if not path.exists():
            path.write_bytes(_get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"))
    fng = cache / "fng.json"
    if not fng.exists():
        fng.write_bytes(_get("https://api.alternative.me/fng/?limit=0"))
    px = pd.read_csv(prices, index_col=0, parse_dates=True)[:END]
    data = {}
    for series in FRED:
        raw = pd.read_csv(io.BytesIO((cache / f"{series}.csv").read_bytes()), index_col=0, parse_dates=True).iloc[:, 0]
        data[series] = pd.to_numeric(raw, errors="coerce").dropna()[:END]
    rows = json.loads(fng.read_text())["data"]
    data["FNG"] = pd.Series({pd.to_datetime(int(r["timestamp"]), unit="s"): int(r["value"]) for r in rows}).sort_index()[:END]
    for ticker in TICKERS:
        data[ticker] = px[ticker].dropna()
    return data


def coverage(data):
    return {name: {"first": s.index[0].date().isoformat(), "last": s.index[-1].date().isoformat(), "rows": len(s),
                   "sha256": hashlib.sha256(s.round(4).to_csv().encode()).hexdigest()[:16]}
            for name, s in sorted(data.items())}


def features(data):
    spy, vix = data["SPY"], data["^VIX"]
    f = pd.DataFrame({"p": spy})
    for n in (20, 50, 200):
        f[f"m{n}"] = (spy / spy.rolling(n).mean() - 1) * 100
    f["r5"], f["r20"] = spy.pct_change(5) * 100, spy.pct_change(20) * 100
    f["vix"] = vix
    f["pk"] = vix.rolling(5).max()
    f["drop"] = (f.pk / f.vix - 1) * 100
    f["fg"] = data["FNG"].reindex(f.index)
    # One-observation lag approximates publication delay.
    f["hy"] = (data["BAMLH0A0HYM2"] * 100).shift(1).reindex(f.index, method="ffill")
    f["cv"] = (data["T10Y2Y"] * 100).shift(1).reindex(f.index, method="ffill")
    for n in (10, 20, 60):
        f[f"f{n}"] = (spy.shift(-n) / spy - 1) * 100
    low = spy[::-1].rolling(20).min()[::-1].shift(-1)
    f["dip20"] = (low / spy - 1) * 100
    return f


def score(r, use_fg, use_hy):
    assets = {"SPY": dict(vs_20d_pct=r.m20, vs_50d_pct=r.m50, return_5d_pct=r.r5, return_20d_pct=r.r20),
              "^VIX": dict(last=r.vix, peak_5d=r.pk, drop_from_5d_peak_pct=r.drop)}
    macro = dict(ism=ISM_CONSTANT, yield_curve_bps=r.cv, hy_oas_bps=r.hy if use_hy else None,
                 fear_greed=r.fg if use_fg else None)
    return worker._streamlit_regime_score(assets=assets, macro=macro)


def table(g, col):
    out = {}
    for key, part in g.groupby(col):
        out[str(key)] = {"days": len(part), "share": round(len(part) / len(g), 3),
                         **{c: round(float(part[c].mean()), 2) for c in ("f10", "f20", "f60", "dip20")}}
    return out


def stability(states):
    s = list(states)
    idx = [i for i in range(1, len(s)) if s[i] != s[i - 1]]
    runs = pd.Series(s).groupby((pd.Series(s) != pd.Series(s).shift()).cumsum()).size()
    return {"changes": len(idx), "changes_per_year": round(len(idx) / len(s) * 252, 1),
            "median_run_sessions": float(runs.median()),
            "reversed_within_5": sum(1 for i, j in zip(idx, idx[1:]) if j - i <= 5 and s[j] == s[i - 1])}


def confirm(states, n=3):
    s, out = list(states), []
    cur = s[0]
    for i, v in enumerate(s):
        if i >= n - 1 and all(x == v for x in s[i - n + 1:i + 1]):
            cur = v
        out.append(cur)
    return out


def study(f, use_hy):
    g = f.dropna(subset=["m20", "m50", "vix", "pk", "fg", "cv"] + (["hy"] if use_hy else [])).copy()
    a = [score(r, True, use_hy) for r in g.itertuples()]
    b = [score(r, False, use_hy) for r in g.itertuples()]
    g["s"], g["w"], g["t"] = [x["score"] for x in a], [x["window"] for x in a], [x["timing"] for x in a]
    g["s2"], g["w2"], g["t2"] = [x["score"] for x in b], [x["window"] for x in b], [x["timing"] for x in b]
    g["confirmed"] = confirm(g.w)
    g["all"] = "all"
    g["bonus"] = (g.s > g.s2).map({True: "fear_bonus", False: "other"})
    g["trend200"] = (g.m200 > 0).map({True: "above_200d", False: "below_200d"})
    eased = (g.pk >= 25) & (g["drop"] >= 20)
    return {
        "first": g.index[0].date().isoformat(), "last": g.index[-1].date().isoformat(), "sessions": len(g),
        "all": table(g, "all"), "by_stance": table(g, "w"), "by_stance_without_sentiment": table(g, "w2"),
        "by_stance_3_close_confirmation": table(g, "confirmed"), "by_timing": table(g, "t"),
        "by_fear_bonus": table(g, "bonus"), "by_200d": table(g, "trend200"),
        "stability": stability(g.w), "stability_3_close_confirmation": stability(g.confirmed),
        "timing_by_stance": {t: {w: int(n) for w, n in row.items()} for t, row in pd.crosstab(g.t, g.w).iterrows()},
        "sentiment": {
            "changes_score_share": round(float((g.s != g.s2).mean()), 3),
            "changes_stance_share": round(float((g.w != g.w2).mean()), 3),
            "changes_timing_share": round(float((g.t != g.t2).mean()), 3),
            "acceptable_days": int((g.t == "Acceptable").sum()),
            "acceptable_from_sentiment_only": int(((g.t == "Acceptable") & ~eased).sum()),
            "wait_days": int((g.t == "Wait").sum()),
            "wait_from_sentiment_only": int(((g.t == "Wait") & (g.fg >= 75) & (g.m20 <= 3)).sum()),
        },
        "vix_easing": {"days": int(eased.sum()), "days_true_20pct_fall": int(((g.pk >= 25) & (1 - g.vix / g.pk >= 0.2)).sum()),
                       "days_while_vix_above_35": int((eased & (g.vix > 35)).sum())},
        "add_weakness_by_year": {str(y): int(n) for y, n in g[g.t == "Add weakness"].index.year.value_counts().sort_index().items()},
    }


def crypto(data):
    b = data["BTC-USD"]
    c = pd.DataFrame({"a": (b / b.rolling(200).mean() - 1) * 100, "b": (b / b.rolling(20).mean() - 1) * 100,
                      "c": (b / b.rolling(730).max() - 1) * 100, "d": b.pct_change(89) * 100,
                      "fg": data["FNG"].reindex(b.index)}).dropna()["2018-03":]
    res = [crypto_regime.assess(btc_vs_200=r.a, btc_vs_20=r.b, drawdown_cycle=r.c, return_90=r.d, fear_greed=r.fg)
           for r in c.itertuples()]
    c["ph"] = [x["cycle"]["phase_number"] for x in res]
    c["op"] = [x["opportunity"]["label"] for x in res]
    return {"first": c.index[0].date().isoformat(), "days": len(c),
            "phase_changes_per_year": round(float((c.ph != c.ph.shift()).iloc[1:].sum()) / len(c) * 365, 1),
            "phase_share": {str(k): round(float(v), 3) for k, v in c.ph.value_counts(normalize=True).sort_index().items()},
            "opportunity_share": {k: round(float(v), 3) for k, v in c.op.value_counts(normalize=True).sort_index().items()},
            "phase1_days": int((c.ph == 1).sum()), "phase1_days_90d_below_minus20": int(((c.ph == 1) & (c.d < -20)).sum()),
            "btc_q4_2025_return_pct": round(float(b["2025-12-31"] / b["2025-09-30"] - 1) * 100, 1)}


def macro(data):
    hy, cv, u, sahm = data["BAMLH0A0HYM2"] * 100, data["T10Y2Y"], data["UNRATE"], data["SAHMREALTIME"]
    d = u.diff().round(1)
    fire = (u >= 4.2) & (d > 0)
    share = lambda m: round(float(m.mean()), 3)
    return {"hy_bps": {"min": round(float(hy.min())), "median": round(float(hy.median())), "max": round(float(hy.max())),
                       "below_350": share(hy < 350), "at_least_400": share(hy >= 400), "at_least_450": share(hy >= 450),
                       "at_least_475": share(hy >= 475)},
            "curve_inverted_share": {"since_2018": share(cv["2018":] < 0), "2023": share(cv["2023"] < 0), "2024": share(cv["2024"] < 0)},
            "t2_firing_months_since_2000": int(fire["2000":].sum()), "t2_firing_months_2010_2019": int(fire["2010":"2019"].sum()),
            "t2_flat_at_or_above_4_2_since_2000": int(((u >= 4.2) & (d == 0))["2000":].sum()),
            "sahm_at_least_0_5_months_since_2000": int((sahm["2000":] >= 0.5).sum())}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=OUT / "results.json")
    args = parser.parse_args()
    data = load(args.cache)
    f = features(data)
    result = {"version": "market-outlook-diagnostic-v1", "research_only": True, "ism_constant": ISM_CONSTANT,
              "coverage": coverage(data), "with_credit_2024": study(f["2024-01-03":], True),
              "without_credit_2018": study(f["2018-03":], False), "crypto": crypto(data), "macro": macro(data)}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=1) + "\n")


if __name__ == "__main__":
    main()
