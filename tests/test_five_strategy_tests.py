import importlib.util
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
