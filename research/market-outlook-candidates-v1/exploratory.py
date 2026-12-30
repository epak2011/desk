"""Post-hoc checks added after seeing results. They do not change any verdict."""
import json, warnings
import numpy as np, pandas as pd
import run as R
warnings.filterwarnings("ignore")
f = R.features()
base = R.stance(R.score(f))
P = {"holdout": (R.H[0][0], R.H[-1][1]), "seen": (R.S[0][0], R.S[-1][1])}
out = {}
c3, up = R.confirm(base), R.confirm(base, True)
for k, (a, z) in P.items():
    x, b = f[a:z], base[a:z]
    o = out[k] = {}
    o["hy_median"] = x.hy.median(); o["hy_ge_475"] = (x.hy >= 475).mean(); o["hy_lt_350"] = (x.hy < 350).mean()
    low = x.ism < 50
    o["ism_low_and_hy_ge_400"] = (x.hy[low] >= 400).mean()
    o["unfav_when_ism_low"] = (b[low] == 0).mean()
    o["f60_ism_low"], o["f60_ism_high"] = x.f60[low].mean(), x.f60[~low].mean()
    o["dip_ism_low"], o["dip_ism_high"] = x.dip20[low].mean(), x.dip20[~low].mean()
    o["unfav_when_below_200"] = (b[x.m200 < 0] == 0).mean()
    sb = R.sim(f, base)[a:z]
    w = sb.pos.mean()
    o["const_mix_sharpe"] = R.sharpe((w * (x.ret - x.cash)).values)
    o["const_mix_cagr"] = ((1 + w * x.ret + (1 - w) * x.cash).prod() ** (252 / len(x)) - 1) * 100
    g = lambda s: (R.sim(f, s)[a:z].x + R.COST * R.sim(f, s)[a:z].turn)
    o["gross_base_sharpe"] = R.sharpe(g(base))
    o["gross_d_confirm3"] = R.sharpe(g(c3)) - R.sharpe(g(base))
    o["gross_d_confirm3_up"] = R.sharpe(g(up)) - R.sharpe(g(base))
    d = (R.sim(f, c3).r - R.sim(f, base).r)[a:z]
    lag = (R.sim(f, c3).pos > R.sim(f, base).pos)[a:z]
    grp = (lag != lag.shift()).cumsum()
    ep = d[lag].groupby(grp[lag]).sum() * 100
    o["delay_episodes"] = len(ep); o["delay_mean"] = ep.mean(); o["delay_share_negative"] = (ep < 0).mean()
    o["delay_loss_only_per_year"] = ep[ep < 0].sum() / (len(x) / 252)
    o["delay_worst"] = ep.min()
    o["worst_delay_end"] = str(d[grp == ep.idxmin()].index[-1].date())
    o["longest_lag"] = int(lag.groupby(grp).sum().max())
    # same-close execution
    def fast(s):
        pos = (s / 2).shift(1).fillna(0)
        return ((pos * (f.ret - f.cash)) - R.COST * pos.diff().abs().fillna(0))[a:z]
    o["sameclose_d_confirm3"] = R.sharpe(fast(c3)) - R.sharpe(fast(base))
    # ablation of inputs
    for nm, alt in {"no_ism": f.assign(ism=60.0), "no_credit": f.assign(hy=375.0)}.items():
        s2 = R.stance(R.score(alt))
        o[nm] = {"d_sharpe": R.sharpe(R.sim(f, s2).x[a:z]) - R.sharpe(sb.x), "risk_sep": R.sep(s2[a:z], x.dip20)}
    # ungated timing
    t, t2 = R.timing(f)[a:z], R.timing(f, False)[a:z]
    W = ["Wait", "Pullback watch"]
    dl = x.delay.dropna()
    val = lambda m: dl.where(m[dl.index], 0.0)
    u = val(t.isin(W))
    for nm, m in {"retire": t == "x", "no_pullback": t == "Wait", **({"no_sentiment": t2.isin(W)} if k == "seen" else {})}.items():
        diff = val(m) - u
        e, n = R.episodes((m != t.isin(W))[dl.index])
        o["ungated_" + nm] = {"d": diff.mean(), "days": n, "episodes": e,
                              "ci90": R.boot(lambda i: diff.values[i].mean(), len(diff)),
                              "blocks": [diff[p:q].mean() for p, q in (R.H if k == "holdout" else R.S)]}
    o["ungated_value"] = u.mean()
    o["delay_any_day"] = dl.mean()
# reconcile with earlier diagnostic
y = f["2024-01-03":]
s_old = R.stance(R.score(y.assign(ism=52.0)))
out["recon_2024"] = {"sep_ism52": R.sep(s_old, y.dip20), "sep_full": R.sep(base[y.index], y.dip20),
                     "share_ism52": s_old.value_counts(normalize=True).to_dict(), "share_full": base[y.index].value_counts(normalize=True).to_dict()}
out["last"] = {"score": int(R.score(f).iloc[-1]), "ism": f.ism.iloc[-1], "hy": f.hy.iloc[-1]}
out = R.rnd(out)
(R.OUT / "exploratory.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out, indent=1))
