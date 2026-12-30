"""Run the pre-registered comparison in PROTOCOL.md. Usage: python run.py"""
import hashlib, json
from pathlib import Path
import numpy as np
import pandas as pd
from engine_reference import _streamlit_regime_score

ROOT = Path(__file__).parent
D, OUT = ROOT / "data", ROOT / "results"
assert hashlib.sha256((ROOT / "PROTOCOL.md").read_bytes()).hexdigest() == (ROOT / "protocol.sha256").read_text().split()[0]

H = [("1998-01-02", "2002-12-31"), ("2003-01-01", "2007-12-31"), ("2008-01-01", "2012-12-31"), ("2013-01-01", "2018-02-28")]
S = [("2018-03-01", "2020-12-31"), ("2021-01-01", "2023-12-31"), ("2024-01-01", "2026-12-29")]
NAMES = {2: "Favorable", 1: "Mixed", 0: "Unfavorable"}
COST = 0.0005


def series(name):
    return pd.read_csv(D / name, index_col=0, parse_dates=True).iloc[:, 0].dropna()


def before(s, idx):
    """Latest value dated strictly before each session."""
    return s.reindex(s.index.union(idx)).ffill().shift(1).reindex(idx)


def ism_daily(s, idx):
    month = idx.to_period("M")
    nth = pd.Series(1, index=idx).groupby(month).cumsum().values
    avail = {}
    for m, v in s.items():
        days = idx[(month == m.to_period("M") + 1) & (nth == 2)]
        if len(days):
            avail[days[0]] = v
    return pd.Series(avail).reindex(idx).ffill()


def features(ism_file="ism.csv"):
    px = pd.read_csv(D / "prices.csv", index_col=0, parse_dates=True)
    spy = px["SPY"].dropna()
    vix = px["^VIX"].dropna()
    rsp = px["RSP"].dropna()
    mac = pd.read_csv(D / "daily_macro.csv", index_col=0, parse_dates=True)
    f = pd.DataFrame({"p": spy})
    for n in (20, 50, 200):
        f[f"m{n}"] = (spy / spy.rolling(n).mean() - 1) * 100
    f["r5"], f["r20"] = spy.pct_change(5) * 100, spy.pct_change(20) * 100
    f["vix"] = vix.reindex(f.index).ffill()
    f["pk"] = vix.rolling(5).max().reindex(f.index).ffill()
    f["drop"] = (f.pk / f.vix - 1) * 100
    f["gap"] = rsp.pct_change(20).reindex(f.index) * 100 - f.r20
    f["hy"] = before(mac.hy.dropna(), f.index) * 100
    f["hy60"] = f.hy.pct_change(60) * 100
    f["cv"] = before(mac.curve.dropna(), f.index) * 100
    f["cash"] = before(mac.tbill.dropna(), f.index) / 100 / 252
    f["ism"] = ism_daily(series(ism_file), f.index)
    fg = series("fear_greed.csv")
    f["fg"] = fg.reindex(pd.date_range(fg.index[0], f.index[-1])).ffill(limit=3).reindex(f.index)
    f["ret"] = spy.pct_change()
    e = spy.shift(-1)
    f["f10"] = (spy.shift(-11) / e - 1) * 100
    f["f60"] = (spy.shift(-61) / e - 1) * 100
    low = spy[::-1].rolling(20).min()[::-1].shift(-2)
    f["dip20"] = (low / e - 1) * 100
    end, late = spy.shift(-21), spy.shift(-11)
    carry = (1 + f.cash).rolling(10).apply(np.prod, raw=True).shift(-11)
    f["delay"] = (carry * end / late - end / e) * 1e4
    return f["1998-01-02":].copy()


def buffered(m50):
    state, out = m50.iloc[0] > 0, []
    for v in m50:
        if v > 1: state = True
        elif v < -1: state = False
        out.append(state)
    return pd.Series(out, index=m50.index)


def timing(f, use_fg=True):
    fg = f.fg if use_fg else f.fg * np.nan
    eased = (f.pk >= 25) & (f["drop"] >= 20)
    return pd.Series(np.select(
        [(f.vix > 35) & (fg < 25), fg >= 75, f.m20 > 3, (f.m20 < 0) & (f.m50 > 0), eased | ((fg <= 35) & (f.r5 > 0))],
        ["Add weakness", "Wait", "Wait", "Pullback watch", "Acceptable"], "Neutral"), index=f.index)


def score(f, c="base"):
    up50 = buffered(f.m50) if c == "trend_buffer" else f.m50 > 0
    dn50 = ~up50 if c == "trend_buffer" else f.m50 < 0
    trend = np.select([(f.m20 > 0) & up50, up50, (f.m20 < 0) & dn50], [2, 1, -2], -1)
    if c == "credit_trend":
        credit = np.select([f.hy60 <= -5, f.hy60 >= 20, f.hy60 >= 10], [1, -2, -1], 0)
    else:
        credit = np.select([f.hy < 350, f.hy >= 475, f.hy >= 400], [1, -2, -1], 0)
    eased = (f.pk >= 25) & (f["drop"] >= 20)
    if c == "vix_fix":
        eased = (f.pk >= 25) & (1 - f.vix / f.pk >= 0.2) & (f.vix <= 35)
    vol = np.select([eased, f.vix > 35, f.vix > 25], [1, -2, -1], 0)
    sent = 0 if c == "no_sentiment" else np.select([(f.fg <= 25) & (f.r5 > 0), (f.fg >= 75) & (f.r20 > 5)], [1, -1], 0)
    macro = np.select([f.ism < 50, f.cv < 0], [-1 if c == "ism_light" else -3, 0 if c == "no_curve" else -1], 0)
    extra = {"ma200": -(f.m200 < 0).astype(int), "breadth": -(f.gap < -1).astype(int)}.get(c, 0)
    return pd.Series(trend + credit + vol + sent + macro + extra, index=f.index)


def stance(s):
    return pd.Series(np.select([s >= 3, s >= 0], [2, 1], 0), index=s.index)


def confirm(st, up_only=False):
    s, out = st.values, []
    cur = s[0]
    for i, v in enumerate(s):
        if up_only and v < cur:
            cur = v
        elif i >= 2 and s[i - 1] == v and s[i - 2] == v:
            cur = v
        out.append(cur)
    return pd.Series(out, index=st.index)


def verify(f):
    sc, st, tm = score(f), stance(score(f)), timing(f)
    for i, r in enumerate(f.itertuples()):
        o = _streamlit_regime_score(
            assets={"SPY": dict(vs_20d_pct=r.m20, vs_50d_pct=r.m50, return_5d_pct=r.r5, return_20d_pct=r.r20),
                    "^VIX": dict(last=r.vix, peak_5d=r.pk, drop_from_5d_peak_pct=r.drop)},
            macro=dict(ism=r.ism, yield_curve_bps=r.cv, hy_oas_bps=r.hy, fear_greed=None if np.isnan(r.fg) else r.fg))
        assert (o["score"], o["window"], o["timing"]) == (sc.iloc[i], NAMES[st.iloc[i]], tm.iloc[i]), r.Index


def sim(f, st):
    pos = (st / 2).shift(2).fillna(st.iloc[0] / 2)
    turn = pos.diff().abs().fillna(0)
    r = pos * f.ret + (1 - pos) * f.cash - COST * turn
    return pd.DataFrame({"st": st, "pos": pos, "turn": turn, "r": r, "x": r - f.cash, "dip": f.dip20})


def sharpe(x):
    x = np.asarray(x)
    sd = x.std()
    return float(x.mean() / sd * np.sqrt(252)) if sd > 0 else 0.0


def sep(a, b):
    j = pd.concat([a, b], axis=1).dropna()
    return float(j.iloc[:, 0].rank().corr(j.iloc[:, 1].rank()))


def metrics(g):
    s = g.st.values
    idx = np.flatnonzero(s[1:] != s[:-1]) + 1
    rev = sum(1 for i, j in zip(idx, idx[1:]) if j - i <= 5 and s[j] == s[i - 1])
    y = len(g) / 252
    eq = (1 + g.r).cumprod()
    return {"sharpe": sharpe(g.x), "cagr": float(eq.iloc[-1] ** (1 / y) - 1) * 100,
            "maxdd": float((eq / eq.cummax().clip(lower=1) - 1).min()) * 100,
            "exposure": float(g.pos.mean()) * 100, "turnover": float(g.turn.sum() / y),
            "changes": len(idx) / y, "reversals": rev / y, "sep": sep(g.st, g.dip)}


def episodes(mask):
    idx = np.flatnonzero(np.asarray(mask))
    return (int(1 + (np.diff(idx) > 20).sum()) if len(idx) else 0), len(idx)


def boot(fn, n):
    rng = np.random.default_rng(7)
    k = int(np.ceil(n / 60))
    vals = [fn(((rng.integers(0, n, k)[:, None] + np.arange(60)) % n).ravel()[:n]) for _ in range(1000)]
    return [float(np.percentile(vals, 5)), float(np.percentile(vals, 95))]


def compare(b, c, a, z, ci=True):
    b, c = b[a:z], c[a:z]
    mb, mc = metrics(b), metrics(c)
    d = c.r - b.r
    y = len(b) / 252
    ep, n = episodes(b.st != c.st)
    out = {"base": mb, "cand": mc, "d": {k: mc[k] - mb[k] for k in mb}, "changed_days": n, "episodes": ep,
           "delay_protect": float(d[c.pos > b.pos].sum() / y * 100), "delay_reenter": float(d[c.pos < b.pos].sum() / y * 100),
           "worst_delay_episode": 0.0}
    lag = c.pos > b.pos
    if lag.any():
        out["worst_delay_episode"] = float(d[lag].groupby((~lag).cumsum()[lag]).sum().min() * 100)
    if ci:
        bx, cx = b.x.values, c.x.values
        out["ci90"] = boot(lambda i: sharpe(cx[i]) - sharpe(bx[i]), len(b))
    return out


def most(flags):
    return sum(flags) >= (3 if len(flags) == 4 else 2)


def verdict(primary, others, n, ep, seen_only):
    if n < 100 or ep < 8: return "insufficient evidence"
    if not primary: return "did not hold up"
    if not all(others.values()): return "mixed"
    return "held up on seen data only" if seen_only else "held up"


def walk(blocks, fn_prior, fn_block, thr):
    """Adopt the candidate for a block only if all earlier data met the threshold."""
    start, picks = blocks[0][0], []
    for (a, z) in blocks[1:]:
        prev = (pd.Timestamp(a) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        picks.append((a, z, bool(fn_prior(start, prev) >= thr)))
    return {"adopted": [p[2] for p in picks], "d": fn_block(picks)}


CANDS = {"confirm3": "stab", "confirm3_up_only": "stab", "trend_buffer": "stab", "no_sentiment": "simp", "no_curve": "simp",
         "ma200": "imp", "credit_trend": "imp", "ism_light": "imp", "breadth": "imp", "vix_fix": "imp"}


def run_cand(f, name, fam):
    base = stance(score(f))
    cand = confirm(base) if name == "confirm3" else confirm(base, True) if name == "confirm3_up_only" else stance(score(f, name))
    blocks, seen_only = (S, True) if name == "no_sentiment" else (H, False)
    if name == "breadth":
        blocks = [("2003-06-02", H[1][1])] + H[2:]
    b, c = sim(f, base), sim(f, cand)
    if seen_only or name == "breadth":
        g = f[blocks[0][0]:]
        b, c = sim(g, base[g.index]), sim(g, cand[g.index])
    P = compare(b, c, blocks[0][0], blocks[-1][1])
    B = [compare(b, c, a, z, ci=False) for a, z in blocks]
    Q = None if seen_only else compare(b, c, S[0][0], S[-1][1])
    d = P["d"]
    thr = 0.05 if fam == "imp" else -0.05
    primary = d["sharpe"] >= thr
    if fam == "stab":
        o = {"fewer_changes": P["cand"]["changes"] <= 0.6 * P["base"]["changes"],
             "fewer_reversals": P["cand"]["reversals"] <= 0.5 * P["base"]["reversals"],
             "blocks": most([x["d"]["sharpe"] >= -0.05 for x in B]), "drawdown": d["maxdd"] >= -3,
             "delay_cost": P["delay_protect"] >= -1.0, "seen": Q["d"]["sharpe"] >= -0.10}
    else:
        o = {"blocks": most([(x["d"]["sharpe"] > 0) if fam == "imp" else (x["d"]["sharpe"] >= -0.05) for x in B]),
             "drawdown": d["maxdd"] >= -2, "separation": d["sep"] >= -0.02}
        if Q: o["seen"] = Q["d"]["sharpe"] >= (0 if fam == "imp" else -0.10)
    allb = blocks if seen_only else blocks + S
    ds = lambda a, z: sharpe(c.x[a:z]) - sharpe(b.x[a:z])
    wf = walk(allb, ds, lambda pk: sharpe(pd.concat([(c if k else b).x[a:z] for a, z, k in pk])) - sharpe(b.x[pk[0][0]:pk[-1][1]]), thr)
    return {"family": fam, "verdict": verdict(primary, o, P["changed_days"], P["episodes"], seen_only),
            "primary_pass": bool(primary), "checks": {k: bool(v) for k, v in o.items()},
            "primary": P, "blocks": [dict(x, span=f"{a[:4]}-{z[:4]}") for x, (a, z) in zip(B, blocks)], "seen": Q, "walk_forward": wf}


def run_timing(f):
    fav = stance(score(f)) == 2
    t, t2 = timing(f), timing(f, False)
    wait = t.isin(["Wait", "Pullback watch"])
    gated = wait & fav
    tests = {"timing_retire": ("simp", gated, gated & False, H), "timing_gated": ("simp", wait, gated, H),
             "timing_no_sentiment": ("simp", gated, t2.isin(["Wait", "Pullback watch"]) & fav, S),
             "timing_no_pullback_delay": ("imp", gated, (t == "Wait") & fav, H)}
    out = {}
    for name, (fam, b, c, blocks) in tests.items():
        ok = f.delay.notna()
        val = lambda p: f.delay.where(p, 0.0)[ok]
        vb, vc = val(b), val(c)
        diff = vc - vb
        def comp(a, z, ci=False):
            x = diff[a:z]
            ch = (b != c)[ok][a:z]
            ep, n = episodes(ch)
            r = {"d": float(x.mean()), "base": float(vb[a:z].mean()), "cand": float(vc[a:z].mean()), "changed_days": n, "episodes": ep,
                 "d_per_changed_day": float(x[ch].mean()) if n else 0.0}
            if ci: r["ci90"] = boot(lambda i: x.values[i].mean(), len(x))
            return r
        seen_only = blocks is S
        P = comp(blocks[0][0], blocks[-1][1], True)
        B = [dict(comp(a, z), span=f"{a[:4]}-{z[:4]}") for a, z in blocks]
        Q = None if seen_only else comp(S[0][0], S[-1][1], True)
        thr = 2.0 if fam == "imp" else -2.0
        o = {"blocks": most([(x["d"] > 0) if fam == "imp" else (x["d"] >= -2) for x in B])}
        if Q: o["seen"] = Q["d"] >= (0 if fam == "imp" else -4)
        wf = walk(blocks if seen_only else H + S, lambda a, z: diff[a:z].mean(),
                  lambda pk: float(pd.concat([diff[a:z] * k for a, z, k in pk]).mean()), thr)
        out[name] = {"family": "timing_" + fam, "verdict": verdict(P["d"] >= thr, o, P["changed_days"], P["episodes"], seen_only),
                     "primary_pass": bool(P["d"] >= thr), "checks": {k: bool(v) for k, v in o.items()},
                     "primary": P, "blocks": B, "seen": Q, "walk_forward": wf}
    return out


def describe(f):
    st, t = stance(score(f)), timing(f)
    g = f.assign(st=st.map(NAMES), t=t, s=st)
    out = {}
    for k, (a, z) in {"holdout": (H[0][0], H[-1][1]), "seen": (S[0][0], S[-1][1])}.items():
        x = g[a:z]
        tab = lambda col: {n: {"days": len(p), "share": len(p) / len(x), "f10": p.f10.mean(), "f60": p.f60.mean(),
                               "dip20": p.dip20.mean(), "delay_bps": p.delay.mean()} for n, p in x.groupby(col)}
        bh = sim(f, st * 0 + 2)[a:z]
        out[k] = {"sessions": len(x), "risk_sep": sep(x.s, x.dip20), "return_sep60": sep(x.s, x.f60),
                  "by_stance": tab("st"), "by_timing": tab("t"),
                  "timing_favorable_only": {n: {"days": len(p), "f10": p.f10.mean(), "delay_bps": p.delay.mean()} for n, p in x[x.s == 2].groupby("t")},
                  "base": metrics(sim(f, st)[a:z]), "buy_hold": {m: v for m, v in metrics(bh).items() if m in ("sharpe", "cagr", "maxdd")},
                  "ism_below_50": float((x.ism < 50).mean()), "curve_inverted": float((x.cv < 0).mean())}
    out["blocks"] = {f"{a[:4]}-{z[:4]}": {"risk_sep": sep(g.s[a:z], g.dip20[a:z]), "return_sep60": sep(g.s[a:z], g.f60[a:z])} for a, z in H + S}
    return out


def rnd(o):
    if isinstance(o, dict): return {k: rnd(v) for k, v in o.items()}
    if isinstance(o, list): return [rnd(v) for v in o]
    if isinstance(o, (float, np.floating)): return None if np.isnan(o) else round(float(o), 3)
    if isinstance(o, np.bool_): return bool(o)
    return o


def main():
    f = features()
    assert f[["m20", "m50", "m200", "vix", "pk", "hy", "hy60", "cv", "ism", "cash"]].notna().all().all()
    verify(f)
    res = {"protocol_sha256": (ROOT / "protocol.sha256").read_text().split()[0], "describe": describe(f),
           "candidates": {**{n: run_cand(f, n, fam) for n, fam in CANDS.items()}, **run_timing(f)}}
    res["ism_light_alt_vintage"] = run_cand(features("ism_alt.csv"), "ism_light", "imp")
    res = rnd(res)
    OUT.mkdir(exist_ok=True)
    (OUT / "results.json").write_text(json.dumps(res, indent=1))
    rows = []
    for n, r in {**res["candidates"], "ism_light_alt_vintage": res["ism_light_alt_vintage"]}.items():
        P, Q = r["primary"], r["seen"]
        key = (lambda x: x["d"]["sharpe"]) if isinstance(P["d"], dict) else (lambda x: x["d"])
        rows.append({"candidate": n, "family": r["family"], "verdict": r["verdict"], "metric": "sharpe" if "base" in P and isinstance(P["d"], dict) else "bps",
                     "diff": key(P), "ci_lo": P["ci90"][0], "ci_hi": P["ci90"][1], "blocks": " ".join(f"{key(b):+.2f}" for b in r["blocks"]),
                     "seen_diff": key(Q) if Q else None, "changed_days": P["changed_days"], "episodes": P["episodes"],
                     "failed": ",".join(k for k, v in r["checks"].items() if not v), "wf_diff": r["walk_forward"]["d"]})
    pd.DataFrame(rows).to_csv(OUT / "summary.csv", index=False)
    print(pd.DataFrame(rows).to_string())


if __name__ == "__main__":
    main()
