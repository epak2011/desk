"""Offline reconciliation of completed studies; never generates a buy instruction.

Annual continuing-account returns are comparable as observations, not as fresh
January account balances. Historical splits here are sensitivity checks, not
untouched holdouts. All source studies and their negative findings are retained.
"""
import argparse
import gzip
import hashlib
import html
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "research_artifacts"
TIE_PP = 0.01
PANELS = [(2011, 2025), (2008, 2025), (2001, 2025)]


def load(name):
    path = ART / (name + ".json.gz")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = json.loads((ART / (name + ".manifest.json")).read_text())
    if digest != manifest["sha256"]:
        raise ValueError("Source manifest mismatch: " + name)
    return json.loads(gzip.decompress(path.read_bytes())), digest


def catalog():
    momentum, mh = load("momentum-review-v1")
    academic, ah = load("academic-stock-v2")
    published, ph = load("published-suite-v1")
    series = {}

    def add(row, name, family, source, digest, execution, daily=False):
        values = pd.Series({int(a["year"]): float(a["return_pct"]) for a in row["annual"]}).sort_index()
        if len(values) != len(row["annual"]) or not np.isfinite(values).all() or (values <= -100).any():
            raise ValueError("Invalid or duplicate annual observation: " + row["id"])
        series[row["id"]] = dict(name=name, family=family, source=source, source_sha256=digest,
                                 execution=execution, annual=values,
                                 source_daily_drawdown_pct=row.get("daily_drawdown_pct") if daily else None,
                                 source_drawdown_period=(row.get("start"), row.get("end")),
                                 first_full_calendar_year=2000)

    # Prefer the longest available annual tape. The daily drawdown in a shorter
    # source window must not be silently carried into a different date window.
    longest = next(w for w in momentum["windows"] if w["id"] == "qqq")
    for r in longest["results"]:
        add(r, {"momentum": "Momentum winners", "broader": "Broader momentum blend",
                "quality_blend": "Momentum + quality", "market_blend": "Momentum + market",
                "trend": "Momentum with trend gate"}.get(r["id"], r["id"]),
            "Academic portfolios" if r["id"] not in ("SPY", "QQQ") else "Benchmark",
            "momentum-review-v1", mh, "Monthly author-history return portfolio; not an executable stock list")
    stock = next(w for w in momentum["head_to_head"] if w["id"] == "stock_long")
    jan, jh = load("standalone-january-v1")
    # Includes 2000, absent from stock_long's month-return construction.
    for key in ("top1", "top3", "top5"):
        r = dict(id=key, annual=[dict(year=a["year"], return_pct=a[key]) for a in jan["periods"][0]["annual_returns"]])
        add(r, "January " + key.replace("top", "Top "), "January stock selection", "standalone-january-v1", jh,
            "Legacy continuing-account January-close rebalance; NOT a new fresh-cash account at each window")
        # The first 2000 observation starts at the January close, whereas the
        # canonical annual controls include the preceding December-close base.
        series[key]['first_full_calendar_year']=2001
    fund = next(w for w in momentum["head_to_head"] if w["id"] == "fund_common")
    for r in fund["results"]:
        if r["id"] in ("TQQQ", "SPXL"):
            add(r, r["id"], "Leveraged exposure", "momentum-review-v1", mh,
                "Actual fund total-return history; daily leverage, expenses/financing embedded", True)
    academic_rows = next(w for w in academic["windows"] if w["id"] == "qqq")["results"]
    for r in academic_rows:
        if r["id"] in ("market", "value", "small_value", "quality", "investment"):
            add(r, {"market": "US market research portfolio", "value": "Deep value", "small_value": "Small value",
                    "quality": "High quality", "investment": "Conservative investment"}[r["id"]],
                "Academic portfolios", "academic-stock-v2", ah, "Monthly author-maintained portfolio; not an ETF or current app rule")
    names = {s["id"]: s["name"] for s in published["protocol"]["strategies"]}
    for r in published["windows"][0]["results"]:
        if r["id"] in names:
            add(r, names[r["id"]], "Published ETF adaptations", "published-suite-v1", ph,
                "Month-end signals; next first-session open; zero-yield cash; ETF adaptation, not exact paper replication")
            # Original 2008 run starts at its first January open, not December's
            # closing portfolio. Preserve that original matched study separately.
            series[r['id']]['first_full_calendar_year']=2009
    return series, {"momentum-review-v1": mh, "academic-stock-v2": ah,
                    "published-suite-v1": ph, "standalone-january-v1": jh}


def counts(a, b):
    if not a.index.equals(b.index):
        raise ValueError("Benchmark dates differ")
    gaps = a - b
    result = dict(better=int((gaps > TIE_PP).sum()), same=int((gaps.abs() <= TIE_PP).sum()),
                  worse=int((gaps < -TIE_PP).sum()), observations=len(gaps))
    assert sum(result[k] for k in ("better", "same", "worse")) == len(gaps)
    return result


def compounded(a):
    return float(np.prod(1 + a.to_numpy() / 100))


def metrics(key, item, all_series, start, end):
    if start < item['first_full_calendar_year']:
        return None
    years = pd.Index(range(start, end + 1))
    a = item["annual"].reindex(years)
    if a.isna().any():
        return None
    spy, qqq = [all_series[k]["annual"].reindex(years) for k in ("SPY", "QQQ")]
    if spy.isna().any() or qqq.isna().any():
        raise ValueError("Missing benchmark observation")
    out = {k: item[k] for k in ("name", "family", "source", "source_sha256", "execution")}
    out.update(id=key, start_year=start, end_year=end, years=len(a),
               geometric_annual_return_pct=(compounded(a) ** (1 / len(a)) - 1) * 100,
               median_year_pct=float(a.median()), mean_year_pct=float(a.mean()),
               best_year_pct=float(a.max()), worst_year_pct=float(a.min()), positive_years=int((a > 0).sum()),
               spy=counts(a, spy), qqq=counts(a, qqq),
               ahead_of_both_years=int(((a-spy > TIE_PP) & (a-qqq > TIE_PP)).sum()),
               median_gap_spy_pp=float((a-spy).median()), median_gap_qqq_pp=float((a-qqq).median()),
               without_best_year_geometric_pct=(compounded(a.drop(a.idxmax())) ** (1 / (len(a)-1)) - 1) * 100,
               annual=[dict(year=int(y), return_pct=float(v)) for y, v in a.items()],
               daily_drawdown_pct=None, monthly_drawdown_pct=None,
               fresh_account_ending_balance=None, eligible_for_live_implementation=False)
    if (start, end) == (2011, 2025):
        out["daily_drawdown_pct"] = item["source_daily_drawdown_pct"]
    out["rolling_five_years"] = {b: dict(better=0, same=0, worse=0, observations=0) for b in ("SPY", "QQQ")}
    for i in range(len(a)-4):
        window = a.iloc[i:i+5]
        for b, benchmark in (("SPY", spy), ("QQQ", qqq)):
            delta = (compounded(window) - compounded(benchmark.loc[window.index])) * 100
            label = "better" if delta > TIE_PP else "worse" if delta < -TIE_PP else "same"
            out["rolling_five_years"][b][label] += 1
            out["rolling_five_years"][b]["observations"] += 1
    out["historical_eras"] = []
    for lo, hi in ((start, min(2017, end)), (max(2018, start), end)):
        if lo > hi:
            continue
        ix = pd.Index(range(lo, hi+1))
        out["historical_eras"].append(dict(start=lo, end=hi, spy=counts(a.loc[ix], spy.loc[ix]), qqq=counts(a.loc[ix], qqq.loc[ix])))
    return out


def build(out):
    series, sources = catalog()
    panels = []
    for lo, hi in PANELS:
        rows = [metrics(k, v, series, lo, hi) for k, v in series.items()]
        panels.append(dict(start_year=lo, end_year=hi, results=[r for r in rows if r],
                           unavailable=[k for k, r in zip(series, rows) if r is None]))
    report = dict(study_id="strategy-evidence-scorecard-v1", research_only=True, eligible_to_implement=False,
                  capital_note="Annual return panel, no deposits. Geometric return is derived from saved annual observations. No fresh-cash ending balances are inferred from legacy rebases.",
                  denominator="Years, not stocks. Benchmark rows are reference rows, excluded from strategy winner counts.",
                  observation_note="All periods have already been inspected. Eras, overlapping rolling windows and best-year removal are descriptive stability checks, not untouched holdout validation.",
                  drawdown_note="Only date-matched daily drawdowns are shown; unavailable daily/monthly paths remain unavailable. Annual worst year is not maximum drawdown.",
                  timing_note="Pullback and TQQQ entry-timing studies use overlapping fixed-horizon cohorts; their win rates are kept separate from annual portfolio win rates. Never-trigger cash is a real result, not an exclusion.",
                  coverage_note="January 2000 starts at its first January close and is not mixed with December-based annual controls. The five ETF adaptations start at the first January 2008 open, so their first full calendar year is 2009; original source-matched 2008 studies remain separate.",
                  sources=sources, panels=panels,
                  implementation_gate="No candidate passes an untouched-history promotion gate from this archive. Independent arithmetic validation cannot establish a predictive edge.")
    out.mkdir(parents=True, exist_ok=True)
    (out/"scorecard.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")
    flat=[]
    for p in panels:
        for r in p["results"]:
            flat.append({k:v for k,v in r.items() if not isinstance(v,(dict,list))} | {f"{b.lower()}_{k}":v for b in ("SPY","QQQ") for k,v in r[b.lower()].items()})
    pd.DataFrame(flat).to_csv(out/"scorecard.csv",index=False)
    sections=[]
    for p in panels:
        lines=[f"## {p['start_year']}–{p['end_year']}\n", "| Strategy | Median year | Mean year | Geometric annual | Ahead of SPY | Ahead of QQQ | Ahead of both | Worst year |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for r in p["results"]:
            ref=r["id"] in ("SPY","QQQ")
            lines.append(f"| {r['name']} | {r['median_year_pct']:.2f}% | {r['mean_year_pct']:.2f}% | {r['geometric_annual_return_pct']:.2f}% | {'Reference' if r['id']=='SPY' else str(r['spy']['better'])+'/'+str(r['years'])} | {'Reference' if r['id']=='QQQ' else str(r['qqq']['better'])+'/'+str(r['years'])} | {'Reference' if ref else str(r['ahead_of_both_years'])+'/'+str(r['years'])} | {r['worst_year_pct']:.2f}% |")
        lines.append("\nUnavailable, not backfilled: "+", ".join(p["unavailable"]))
        sections.append("\n".join(lines))
    intro="# Consolidated strategy evidence\n\n"+"\n\n".join(report[k] for k in ("capital_note","denominator","observation_note","drawdown_note","timing_note","coverage_note","implementation_gate"))+"\n\n"
    (out/"review.md").write_text(intro+"\n\n".join(sections)+"\n")
    return report


if __name__ == "__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--out", type=Path,required=True)
    args=parser.parse_args();r=build(args.out)
    print(json.dumps({"panels":[dict(start=p['start_year'],end=p['end_year'],strategies=len(p['results'])-2) for p in r['panels']],"eligible_to_implement":False}))
