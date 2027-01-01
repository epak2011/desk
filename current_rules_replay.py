"""Versioned replay of the hosted technical pipeline, never historical AI advice."""
import hashlib
import json
from pathlib import Path
import pandas as pd
import live_rules
import date_aligned_rs

REPLAY_ID = "current-hosted-technical-replay-v1"
SOURCES = ("current_rules_replay.py", "live_rules.py", "date_aligned_rs.py", "missing_history.py")


def compute(stock, benchmark):
    """Match the worker's two-year input window using only known daily bars."""
    if stock is None or stock.empty or benchmark is None or benchmark.empty:
        return None
    # Use each exchange's calendar date, matching date_aligned_rs; comparing
    # UTC crypto midnight with New York midnight would drop the same-day SPY bar.
    stock_days = date_aligned_rs._days(stock.index)
    bench_days = date_aligned_rs._days(benchmark.index)
    end = stock_days[-1]
    start = end - pd.DateOffset(years=2)
    return live_rules.compute(stock[(stock_days >= start) & (stock_days <= end)],
                              benchmark[(bench_days >= start) & (bench_days <= end)])


def replay(histories, benchmark, **kwargs):
    import backtest_runner
    if "compute" in kwargs:
        raise ValueError("Hosted replay fixes its technical computation.")
    root = Path(__file__).parent
    frozen = {name: (root / name).read_text() for name in SOURCES}
    report = backtest_runner.replay(histories, benchmark, compute=compute, **kwargs)
    report["frozen_sources"].update(frozen)
    report["code_sha256"].update({name: hashlib.sha256(text.encode()).hexdigest() for name, text in frozen.items()})
    report.update(replay_id=REPLAY_ID, engine_version=live_rules.VERSION,
                  app_parity={"scope": "Hosted deterministic technical calls on archived completed daily inputs",
                              "history_window": "two calendar years through each decision close",
                              "excludes": ["historical provider availability and revisions", "historical AI narrative", "user discretionary execution"],
                              "execution": "Explicit backtest_runner assumptions; not exact historical app execution"})
    for manifest in report["strategy_manifests"].values():
        manifest.pop("strategy_id", None)
        manifest.update(replay_id=REPLAY_ID, engine_version=live_rules.VERSION, source_sha256=report["code_sha256"])
        manifest["label"] = f"{manifest.get('label', '')} ({REPLAY_ID})"
        manifest["strategy_id"] = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    return report
