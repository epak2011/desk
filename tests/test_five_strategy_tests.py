import importlib.util
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "published_suite"))
import run_suite

spec = importlib.util.spec_from_file_location("five_strategy_tests", ROOT / "scripts/run_five_strategy_tests.py")
study = importlib.util.module_from_spec(spec)
spec.loader.exec_module(study)


def test_classification_tolerance():
    assert study.classify(0.02) == "better"
    assert study.classify(-0.02) == "worse"
    assert study.classify(0.01) == "same"
    assert study.classify(-0.01) == "same"


def test_faber_uses_only_trailing_month_end_prices():
    index = pd.to_datetime(["2020-01-31", "2020-02-28", "2020-03-31", "2020-04-30", "2020-05-29",
                            "2020-06-30", "2020-07-31", "2020-08-31", "2020-09-30", "2020-10-30"])
    history = pd.DataFrame({ticker: [10.0] * 9 + [11.0] for ticker in run_suite.GLOBAL}, index=index)
    history.loc[index[-1], "DBC"] = 9.0
    weights = run_suite.allocation("faber", history)
    assert weights["SPY"] == 0.2
    assert weights["DBC"] == 0.0
    future = history.copy()
    future.loc[pd.Timestamp("2020-11-30")] = 1.0
    assert run_suite.allocation("faber", history) == run_suite.allocation("faber", future.loc[:index[-1]])


def test_coverage_stops_at_2025_and_names_qqq_separately():
    assert study.COVERAGE["last_session"] == "2025-12-31"
    assert "2026" in study.COVERAGE["partial_2026"]
    assert "QQQ" in study.run_suite.REQUIRED
    summary = json.loads((ROOT / "research_artifacts/five-strategy-tests-v1/summary.json").read_text())
    assert summary["coverage"]["last_session"] == "2025-12-31"
    primary = [row for row in summary["summaries"] if row["window"] == "common_completed"]
    assert len(primary) == 5
    for row in primary:
        assert row["vs_qqq"]["better"] + row["vs_qqq"]["same"] + row["vs_qqq"]["worse"] == 18
        assert row["end"] == "2025-12-31"
        assert "Daily closing mark" in row["drawdown_basis"]


def test_archived_hold_and_spy_counts_are_unchanged():
    live = json.loads((ROOT / "research_artifacts/five-strategy-tests-v1/summary.json").read_text())
    archived = json.loads((ROOT / "research_artifacts/five-strategy-tests-v1/archived-2008-2025/summary.json").read_text())
    prior = {(row["window"], row["strategy"]): row for row in archived["summaries"]}
    for row in live["summaries"]:
        old = prior[(row["window"], row["strategy"])]
        assert row["vs_hold"] == old["vs_hold"]
        assert row["vs_spy"] == old["vs_spy"]
        assert row["strategy_final_value"] == old["strategy_final_value"]
