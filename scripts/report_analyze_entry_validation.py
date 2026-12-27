"""Audit exported entry-validation traces and generate the research report."""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import analyze_entry_validation as study


def close(a, b, atol=0.02):
    return np.isclose(np.asarray(a, dtype=float), np.asarray(b, dtype=float), rtol=2e-8, atol=atol)


def audit(out):
    rows = pd.read_csv(out / "windows.csv.gz")
    ledger = pd.read_csv(out / "action-ledger.csv.gz")
    signals = pd.read_csv(out / "signals.csv.gz")
    frozen = json.loads((out / "frozen-manifest.json").read_text())
    cal = study.calendar()
    dates = [study.daystr(d) for d in cal]
    positions = {d: i for i, d in enumerate(dates)}
    tape = {(t, d): a for t, d, a in signals[["ticker", "date", "action"]].itertuples(index=False, name=None)}
    errors = []
    counts = {"windows": len(rows), "scored_windows": 0, "decision_checks": 0,
              "ledger_accounts": 0, "cross_horizon_pairs": 0}

    def fail(message):
        if len(errors) < 100:
            errors.append(message)
        counts["errors"] = counts.get("errors", 0) + 1

    if rows.duplicated(["ticker", "origin", "horizon"]).any():
        fail("Duplicate window")
    if signals.duplicated(["ticker", "date"]).any():
        fail("Duplicate signal")
    expected = frozen["requested_stocks"] * sum(frozen["calendar"]["mature_origins"].values())
    if len(rows) != expected:
        fail(f"Expected {expected} windows, found {len(rows)}")

    scored = rows[rows.status == "scored"].copy()
    for r in scored.itertuples(index=False):
        counts["scored_windows"] += 1
        o, end = positions[r.origin], positions[r.endpoint]
        if end - o + 1 != r.horizon:
            fail(f"Endpoint mismatch {r.ticker} {r.origin} {r.horizon}")
        never = bool(r.never_bought)
        last = end if never else positions[r.fill_date]
        for fill in range(o, last + 1):
            action = tape.get((r.ticker, dates[fill - 1]))
            counts["decision_checks"] += 1
            if action not in study.KNOWN:
                fail(f"Missing or unknown decision {r.ticker} {r.origin} {dates[fill-1]}")
                break
            if not never and fill == last:
                if action not in study.ENTRY or action != r.entry_action or r.signal_date != dates[fill - 1]:
                    fail(f"Invalid entry {r.ticker} {r.origin} {r.horizon}")
            elif action in study.ENTRY:
                fail(f"Earlier entry skipped {r.ticker} {r.origin} {r.horizon}")
        if r.waiting_sessions != (r.horizon if never else last - o):
            fail(f"Waiting duration mismatch {r.ticker} {r.origin}")
        if not close(r.gap_pp, r.rules_return_pct - r.control_return_pct, atol=1e-6):
            fail(f"Gap mismatch {r.ticker} {r.origin}")
        if r.waiting_sessions == 0 and not close(r.gap_pp, 0, atol=1e-6):
            fail(f"Immediate entry differs from control {r.ticker} {r.origin}")
        if never and not close(r.rules_terminal, study.CAPITAL):
            fail(f"Never-buy account is not cash {r.ticker} {r.origin}")

    lookup = {(r.ticker, r.origin, r.horizon): r for r in scored.itertuples(index=False)}
    for key, group in ledger.groupby(["ticker", "origin", "horizon", "arm"], sort=False):
        counts["ledger_accounts"] += 1
        r = lookup.get(key[:3])
        if r is None:
            fail(f"Ledger without scored window {key}")
            continue
        arm = "rules" if key[3] == "rules" else "control"
        cash, shares = study.CAPITAL, 0.0
        buys = 0
        for e in group.itertuples(index=False):
            if e.event == "buy":
                buys += 1
                if not (e.signal_date < e.date and r.origin <= e.date <= r.endpoint):
                    fail(f"Invalid fill timing {key}")
                if positions[e.date] != positions[e.signal_date] + 1:
                    fail(f"Fill is not next session {key}")
                shares = e.quantity
                cash += e.cash_change
                if not close(shares * e.price, study.CAPITAL):
                    fail(f"Purchase amount mismatch {key}")
            elif e.event == "split":
                shares *= e.quantity
            elif e.event == "dividend":
                cash += e.cash_change
                if not close(e.cash_change, shares * e.price):
                    fail(f"Dividend mismatch {key}")
            elif e.event == "terminal_mark":
                if e.date != r.endpoint or not close(cash + shares * e.price, getattr(r, arm + "_terminal")):
                    fail(f"Terminal mismatch {key}")
            else:
                fail(f"Unknown ledger event {key}")
            if not close(cash, e.cash) or not close(shares, e.shares, atol=1e-6):
                fail(f"Cash or share mismatch {key}")
        expected_buys = 0 if arm == "rules" and bool(r.never_bought) else 1
        if buys != expected_buys:
            fail(f"Purchase count mismatch {key}")
    if counts["ledger_accounts"] != 2 * len(scored):
        fail("Ledger account count mismatch")

    short = scored[scored.horizon == 63].set_index(["ticker", "origin"])
    long = scored[scored.horizon == 252].set_index(["ticker", "origin"])
    common = short.index.intersection(long.index)
    for key in common:
        a, b = short.loc[key], long.loc[key]
        counts["cross_horizon_pairs"] += 1
        if not bool(a.never_bought):
            if a.fill_date != b.fill_date:
                fail(f"Cross-horizon entry mismatch {key}")
        elif not bool(b.never_bought) and b.waiting_sessions < 63:
            fail(f"Cross-horizon waiting mismatch {key}")

    summary = pd.read_csv(out / "summary.csv", dtype={"period": str})
    for r in summary.itertuples(index=False):
        if r.better + r.same + r.worse != r.denominator:
            fail(f"Summary partition mismatch {r.horizon} {r.period}")
        if r.denominator and not np.isclose(r.better_pct + r.same_pct + r.worse_pct, 100):
            fail(f"Summary percentage mismatch {r.horizon} {r.period}")
    counts.setdefault("errors", 0)
    result = {"passed": counts["errors"] == 0, **counts, "error_examples": errors}
    study.write_json(out / "export-audit.json", result)
    if not result["passed"]:
        raise AssertionError(json.dumps(result, indent=2))
    return result


def fmt(value, digits=2):
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value):,.{digits}f}"


def markdown(headers, data):
    lines = ["| " + " | ".join(headers) + " |",
             "| " + " | ".join("---" for _ in headers) + " |"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in data]
    return "\n".join(lines)


def report(out, doc):
    frozen = json.loads((out / "frozen-manifest.json").read_text())
    qa = json.loads((out / "qa.json").read_text())
    run = json.loads((out / "run-audit.json").read_text())
    exported = json.loads((out / "export-audit.json").read_text())
    if not qa["passed"] or not exported["passed"]:
        raise ValueError("Report requires passing QA")
    summary = pd.read_csv(out / "summary.csv", dtype={"period": str})
    rows = pd.read_csv(out / "windows.csv.gz")
    scored = rows[rows.status == "scored"].copy()
    benchmarks = pd.read_csv(out / "benchmarks.csv")
    universe = json.loads((ROOT / "research/analyze-entry-validation-v1/universe.json").read_text())

    main, waiting, secondary = [], [], []
    for h in study.HORIZONS:
        for period in ["2021-2025"] + [str(y) for y in study.POLICY["years"]]:
            agg = "stocks_equal_years" if period == "2021-2025" else "stocks_within_year"
            r = summary[(summary.horizon == h) & (summary.period == period) & (summary.aggregation == agg)].iloc[0]
            if r.requested_windows == 0:
                main.append([h, period, "No mature windows", "—", "—", "—", "—", "—"])
                continue
            counts = " / ".join(f"{int(r[k])} ({fmt(r[k+'_pct'],1)}%)" for k in ("better", "same", "worse"))
            main.append([h, period, int(r.denominator), counts, fmt(r.mean_gap_pp), fmt(r.median_gap_pp),
                         f"{fmt(r.p5_gap_pp)} / {fmt(r.p95_gap_pp)}",
                         f"{int(r.scored_windows):,}/{int(r.requested_windows):,}"])
            waiting.append([h, period, fmt(r.mean_waiting_sessions, 1), fmt(r.median_waiting_sessions, 1),
                            f"{int(r.never_bought_windows):,} ({fmt(r.never_bought_pct,1)}%)",
                            f"{fmt(r.mean_waiting_cash_fraction*100,1)}%",
                            fmt(r.mean_control_return_during_wait_pct),
                            fmt(r.median_entry_price_difference_pct),
                            f"{int(r.cash_only_better_windows)} / {int(r.cash_only_same_windows)} / {int(r.cash_only_worse_windows)}"])
    for r in summary[summary.aggregation.str.startswith("secondary")].to_dict("records"):
        secondary.append([r["horizon"], r["aggregation"].replace("secondary_", ""), int(r["denominator"]),
                          f"{fmt(r['better_pct'],1)} / {fmt(r['same_pct'],1)} / {fmt(r['worse_pct'],1)}",
                          fmt(r["mean_gap_pp"]), fmt(r["median_gap_pp"])])

    diagnostics = []
    attribution = []
    for h in study.HORIZONS:
        s = scored[scored.horizon == h]
        r = summary[(summary.horizon == h) & (summary.aggregation == "stocks_equal_years")].iloc[0]
        diagnostics.append([h, fmt(r.material_better_pct, 1), fmt(r.material_worse_pct, 1),
                            fmt(s.rules_return_pct.mean()), fmt(s.control_return_pct.mean()),
                            fmt(s.rules_max_drawdown_pct.mean()), fmt(s.control_max_drawdown_pct.mean()),
                            int(s.fill_at_or_below_signal_stop.eq(True).sum())])
        groups = [
            ("Immediate entry", s.waiting_sessions == 0),
            ("Delayed entry", (s.waiting_sessions > 0) & ~s.never_bought.astype(bool)),
            ("Never bought", s.never_bought.astype(bool)),
        ]
        for name, mask in groups:
            g = s[mask]
            attribution.append({"horizon": h, "group": name, "windows": len(g),
                                "mean_gap_pp": g.gap_pp.mean(),
                                "median_gap_pp": g.gap_pp.median(),
                                "contribution_to_all_window_mean_gap_pp": g.gap_pp.sum() / len(s) if len(s) else None})
    study.write_csv(out / "waiting-attribution.csv", attribution)

    # Match benchmark dates to each scored stock window; supplementary context only.
    bench_rows = []
    for symbol in ("SPY", "QQQ"):
        b = benchmarks[benchmarks.ticker == symbol][["origin", "horizon", "return_pct"]]
        merged = scored.merge(b, on=["origin", "horizon"], how="left", validate="many_to_one")
        for h in study.HORIZONS:
            m = merged[merged.horizon == h]
            bench_rows.append([symbol, h, fmt(m.return_pct.mean()),
                               fmt((m.rules_return_pct - m.return_pct).mean()),
                               fmt((m.control_return_pct - m.return_pct).mean())])

    excluded = []
    for symbol in universe["universe"]:
        r = frozen["symbols"][symbol]
        if r["status"] != "valid":
            excluded.append([symbol, r["reason"].replace("|", "/")])
    reasons = [[k, f"{v:,}"] for k, v in run["blocked_reasons"].items()]
    differences = [w for w in qa["window_sensitivity"]["details"] if not w["same_action"]]
    difference_text = "; ".join(
        f"{w['ticker']} on {w['date']}: two-year `{w['two_year_action']}`, available prefix `{w['available_prefix_action']}`"
        for w in differences) or "None"

    conclusions = []
    for h in study.HORIZONS:
        r = summary[(summary.horizon == h) & (summary.aggregation == "stocks_equal_years")].iloc[0]
        conclusions.append(
            f"Over {h} sessions, waiting for an entry label did better for **{int(r.better)} of {int(r.denominator)} stocks "
            f"({fmt(r.better_pct,1)}%)**, the same for {int(r.same)} ({fmt(r.same_pct,1)}%), and worse for "
            f"{int(r.worse)} ({fmt(r.worse_pct,1)}%). The median stock gap was **{fmt(r.median_gap_pp)} percentage points**.")

    rel = "../research_artifacts/analyze-entry-validation-v1"
    text = f"""# Analyze entry-only historical validation results

{" ".join(conclusions)}

Most stocks lagged the immediate purchase in every origin year with mature windows, at both horizons. This is a reconstruction using the current Analyze source on a new Yahoo download from December 27, 2026. It is **not an exact replication** of the archived November 2026 data and does not represent recorded historical recommendations or personal trades. Research only; no production changes.

## Scope and method

The fixed protocol is [analyze-historical-validation-v1.md](analyze-historical-validation-v1.md). The cohort contains all 504 equity lines from the archived November 4, 2026 IVV S&P 500 proxy. Of these, {frozen['valid_stocks']} had valid downloaded histories and {run['scored_stocks']} contributed at least one scored window. This is a current-survivor sample, not historical index membership.

Each independent account starts with $10,000, entirely allocated to one stock sleeve. The immediate control buys at the first trading session's open of each month. The rules account buys the whole sleeve at the next open after the first Enter, Enter Now, or Accumulate label, following the literal fixed protocol without an additional invalidation gate. Both accounts then hold to the same endpoint. If no label occurs, the rules account remains cash and is included. Signals use the preceding completed close and the two calendar years through that close, with original positional relative strength and unaccelerated level detection.

Cash yield, commissions, slippage, and taxes are zero. Splits change share quantities; dividends are credited as cash on the ex-date to previously held shares. Endpoints are closing valuations, not sales.

For each stock, year, and horizon, monthly paired return gaps are averaged equally. The combined result averages each stock's available years equally and classifies that stock once. A gap within ±0.01 percentage points is the same. All returns are cumulative, not annualized.

## Stock outcomes

Gap = rules return minus immediate-purchase return, in percentage points.

{markdown(["Sessions", "Origin year", "Stocks", "Better / same / worse", "Mean gap", "Median gap", "5th / 95th percentile", "Scored / requested windows"], main)}

No 252-session window starting in 2025 ends by December 31, 2025. November and December 2025 also lack mature 63-session windows within the study period. These immature windows were not scored.

## Waiting diagnostics

These diagnostics weight scored windows equally. Waiting sessions count opening sessions before purchase; never-buy windows count the full horizon. Entry-price difference compares split-adjusted purchase prices with the immediate purchase.

{markdown(["Sessions", "Origin year", "Mean wait", "Median wait", "Never bought", "Average time in cash", "Mean control return during wait (%)", "Median entry-price difference (%)", "Cash-only better / same / worse"], waiting)}

Cash-only wins occur because the stock declined while the account held cash; they are not successful purchases. Further distributions, including dollar-equivalent waiting cash and positive and negative returns during waiting, are in [summary.csv]({rel}/summary.csv).

{markdown(["Sessions", "Group", "Windows", "Mean gap", "Median gap", "Contribution to mean gap"], [[a["horizon"], a["group"], f"{a['windows']:,}", fmt(a["mean_gap_pp"]), fmt(a["median_gap_pp"]), fmt(a["contribution_to_all_window_mean_gap_pp"])] for a in attribution])}

## Additional context

{markdown(["Sessions", "Stocks > +1 pp (%)", "Stocks < −1 pp (%)", "Mean rules return (%)", "Mean control return (%)", "Mean rules max drawdown (%)", "Mean control max drawdown (%)", "Fills at/below signal stop"], diagnostics)}

The ±1 percentage-point columns are descriptive context. Returns and daily-close drawdowns in this table are averages across windows. The last column records fills that the earlier no-force study would have canceled; this study follows the current protocol and retains those fills.

{markdown(["Sessions", "Secondary aggregation", "Units", "Better / same / worse (%)", "Mean gap", "Median gap"], secondary)}

Supplementary index context, matched to the same scored stock windows:

{markdown(["Index", "Sessions", "Mean index return (%)", "Rules minus index (pp)", "Immediate stock minus index (pp)"], bench_rows)}

## Coverage and exclusions

{markdown(["Ticker", "Reason"], excluded)}

The previous study's HOLX, HUBB, and VYLR exclusions remain. HUBB has inconsistent OHLC data on May 5, 2021. AES and TECH also returned no data on a retry. No replacement securities were substituted. Q had valid data but no scored window because its downloaded history began in October 2025.

{markdown(["Blocked paired-window reason", "Windows"], reasons)}

Every blocked window is retained in the per-window export. See [exclusions.csv]({rel}/exclusions.csv) for counts by ticker.

## Verification

- {qa['checks']} fidelity and boundary checks passed with {qa['mismatches']} mismatches before the return calculation.
- {run['computed_signals']:,} distinct stock-session signals were computed with the original adapter.
- Independent provider-unit accounting reconciled every terminal account; maximum difference ${run['max_accounting_error_usd']:.2e} USD.
- Export audit checked {exported['decision_checks']:,} decisions, {exported['ledger_accounts']:,} account ledgers, and {exported['cross_horizon_pairs']:,} pairs of horizons, with {exported['errors']} errors.
- Comparing two-year inputs with the longer available downloaded prefix changed the action at {qa['window_sensitivity']['action_differences']} of {qa['window_sensitivity']['checkpoints']} checkpoints. {difference_text}. The longer prefix begins in December 2018, so it is not a complete earlier-history dataset. The reported results use only two-year inputs.

## Full management

The separate APP_FIXED convention was not rerun. Archived notes document a $100,000 account, 1% risk, a 25% position cap, starter/normal/full fractions, one-third trims, and break-even stops. The available readable evidence does not fully specify repeated additions, priority among simultaneous instructions, target updates after additions, and reentry. The original implementation is attached to the Notion study as `app-replay-summary-code-qa.zip`, which this environment could not retrieve. Exact reconstruction therefore requires that archived code or a newly frozen specification. See [app-fixed-status.json]({rel}/app-fixed-status.json).

Previous results are preserved unchanged in [previous/]({rel}/previous/). In the earlier continuous APP_FIXED study, 120 of 485 stocks beat holding and 365 lagged, with a mean account gap of −18.34 percentage points under lagged cash yield. With zero cash yield, 80 of 485 beat holding. Those results use different sizing, dates, and management and are not pooled with this entry-only test.

## Limitations

Monthly windows overlap, the same stocks recur across years, and some issuers have multiple share classes. The history was previously inspected. Delisted securities and historical index membership are absent, and provider data may have been revised. Complex corporate actions follow the provider's recorded adjustments. The test isolates entry timing and does not model discretionary sizing or exits.

## Files and reproduction

- [Frozen inputs, policy, and source hashes]({rel}/frozen-manifest.json)
- [Per-window results]({rel}/windows.csv.gz), [stock-year results]({rel}/stock-year.csv), [stock results]({rel}/stocks.csv)
- [Action, cash, and share ledger]({rel}/action-ledger.csv.gz), [decision tape]({rel}/signals.csv.gz)
- [Summary counts]({rel}/summary.json), [fidelity checks]({rel}/qa.json), [export audit]({rel}/export-audit.json)
- [Standalone dashboard]({rel}/dashboard.html)

Raw daily provider files are not committed. To reproduce with a new download, use a separate output directory because provider revisions can change the data:

```bash
python3 scripts/download_validation_inputs.py --start 2020-03-01 --end 2025-12-31 --universe-file research/analyze-entry-validation-v1/universe.json --output-dir /tmp/analyze-download
python3 scripts/analyze_entry_validation.py freeze --download /tmp/analyze-download --output /tmp/analyze-results
python3 scripts/analyze_entry_validation.py qa --download /tmp/analyze-download --output /tmp/analyze-results
python3 scripts/analyze_entry_validation.py run --download /tmp/analyze-download --output /tmp/analyze-results --cache /tmp/analyze-cache
python3 scripts/report_analyze_entry_validation.py --output /tmp/analyze-results --doc /tmp/analyze-results/report.md
```

The downloader exits with an error if any symbol is unavailable, while retaining successful files and recording failures. The freeze step records those failures explicitly.
"""
    doc.write_text(text)

    def table(headers, data):
        head = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)
        body = "".join("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in row) + "</tr>" for row in data)
        return f"<div class='scroll'><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"

    stocks = pd.read_csv(out / "stocks.csv")
    stock_data = stocks.round(4).to_json(orient="records")
    dashboard = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Analyze entry-only historical validation</title>
<style>
body{{font:15px/1.5 system-ui,sans-serif;margin:0;background:#f6f7f9;color:#17202a}}main{{max-width:1200px;margin:auto;padding:24px}}
h1{{font-size:28px}}h2{{margin-top:32px;font-size:20px}}.scroll{{overflow:auto;background:white;border:1px solid #dce1e6;border-radius:8px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{padding:9px 10px;text-align:right;border-bottom:1px solid #e6e9ed;white-space:nowrap}}
th{{background:#edf0f3}}th:first-child,td:first-child{{text-align:left}}input,select{{padding:8px;margin:0 8px 10px 0;font:inherit}}
</style></head><body><main>
<h1>Analyze entry-only historical validation</h1>
<p>{" ".join(html.escape(c.replace("**","")) for c in conclusions)}</p>
<p>2021–2025, $10,000 per independent stock account. Waiting for the current source's entry label versus buying the same stock immediately. Zero costs and zero cash yield. New provider vintage; current-survivor cohort. Gaps are cumulative percentage points.</p>
<h2>Stock outcomes</h2>
{table(["Sessions","Origin year","Stocks","Better / same / worse","Mean gap","Median gap","5th / 95th percentile","Scored / requested"],main)}
<h2>Waiting</h2>
{table(["Sessions","Origin year","Mean wait","Median wait","Never bought","Time in cash","Control return during wait (%)","Median entry-price difference (%)","Cash-only better / same / worse"],waiting)}
<h2>Individual stocks</h2>
<input id="q" placeholder="Filter ticker" aria-label="Filter ticker">
<select id="h" aria-label="Horizon"><option value="63">63 sessions</option><option value="252">252 sessions</option></select>
<select id="c" aria-label="Classification"><option value="">All outcomes</option><option>better</option><option>same</option><option>worse</option></select>
<div class="scroll"><table><thead><tr><th>Ticker</th><th>Years</th><th>Windows</th><th>Mean gap (pp)</th><th>Outcome</th><th>Mean wait</th><th>Never bought</th></tr></thead><tbody id="stocks"></tbody></table></div>
<p>Full-management APP_FIXED was not rerun because its complete archived implementation was unavailable. Previous negative results are preserved separately.</p>
</main><script>
const data={stock_data};
function render(){{
 const q=document.getElementById('q').value.toUpperCase(),h=Number(document.getElementById('h').value),c=document.getElementById('c').value;
 const body=document.getElementById('stocks');body.replaceChildren();
 for(const r of data){{
  if(r.horizon!==h||!r.ticker.includes(q)||(c&&r.classification!==c))continue;
  const tr=document.createElement('tr');
  for(const v of [r.ticker,r.years,r.windows,r.mean_gap_pp.toFixed(2),r.classification,r.mean_waiting_sessions.toFixed(1),r.never_bought_windows]){{
   const td=document.createElement('td');td.textContent=v;tr.appendChild(td);
  }}
  body.appendChild(tr);
 }}
}}
for(const id of ['q','h','c'])document.getElementById(id).addEventListener('input',render);
render();
</script></body></html>
"""
    (out / "dashboard.html").write_text(dashboard)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "research_artifacts/analyze-entry-validation-v1")
    parser.add_argument("--doc", type=Path, default=ROOT / "docs/analyze-entry-validation-results.md")
    args = parser.parse_args()
    print(json.dumps(audit(args.output), indent=2))
    report(args.output, args.doc)


if __name__ == "__main__":
    main()
