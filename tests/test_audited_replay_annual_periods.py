"""Annual-period flags follow the NYSE calendar, not the archive cutoff."""
import gzip
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts/audited_app_replay")]

import report


def test_archive_cutoff_cannot_become_a_completed_calendar_year():
    assert report.nyse_partial_year("2026-01-02", "2026-11-05") is True
    assert report.nyse_partial_year("2026-01-02", "2026-12-31") is False


def test_new_year_holiday_and_late_listing_are_honored():
    assert report.nyse_partial_year("2021-01-04", "2021-12-31") is False
    assert report.nyse_partial_year("2021-08-02", "2021-12-31") is True


def test_reporter_requalifies_a_stale_complete_year_flag(tmp_path):
    identity = {"fixture": "annual-period"}
    dates = ["2026-01-02", "2026-11-05"]
    modes = ["APP_FIXED", "HOLD_STOCK_25", "HOLD_SPY_25", "HOLD_QQQ_25"]
    curves = {mode: [100000.0, 100000.0] for mode in modes}
    annual = []
    rows = []
    for mode in modes:
        rows.append({
            "ticker": "AAA",
            "mode": mode,
            "start": dates[0],
            "end": dates[-1],
            "common_2021_start": False,
            "final_value": 100000.0,
            "return_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "same_stock_final_value": 100000.0,
            "spy_final_value": 100000.0,
            "qqq_final_value": 100000.0,
            "same_stock_gap_dollars": 0.0,
            "spy_gap_dollars": 0.0,
            "qqq_gap_dollars": 0.0,
        })
        annual.append({
            "ticker": "AAA",
            "mode": mode,
            "year": 2026,
            "start": dates[0],
            "end": dates[-1],
            "partial_year": False,
            "return_pct": 0.0,
        })
    record = {
        "identity": identity,
        "ticker": "AAA",
        "status": "included",
        "reason": None,
        "phase": None,
        "start": dates[0],
        "end": dates[-1],
        "sessions": 2,
        "common_2021_start": False,
        "reused_calls": 0,
        "recomputed_calls": 2,
        "action_changes_from_prior_tape": 0,
        "source_checks": [],
        "rows": [row for row in rows if row["mode"] == "APP_FIXED"],
        "annual": [row for row in annual if row["mode"] == "APP_FIXED"],
        "dates": dates,
        "curves": {"APP_FIXED": curves["APP_FIXED"], "HOLD_STOCK_25": curves["HOLD_STOCK_25"], "HOLD_SPY_25": curves["HOLD_SPY_25"], "HOLD_QQQ_25": curves["HOLD_QQQ_25"]},
        "fills": {"APP_FIXED": []},
        "raises": {"APP_FIXED": []},
        "cancels": {"APP_FIXED": []},
    }
    # report.build compares headline rows for every policy mode. Keep the other
    # modes present so the fixture stays a reporting check, not a strategy run.
    for mode in ("UNAMBIGUOUS_CONTROL", "ENTRY_HOLD", "TECHNICAL_FULL"):
        suffix = "_100" if mode == "TECHNICAL_FULL" else "_25"
        record["rows"].append({**rows[0], "mode": mode})
        record["annual"].append({**annual[0], "mode": mode, "partial_year": False})
        record["curves"][mode] = [100000.0, 100000.0]
        record["curves"]["HOLD_STOCK" + suffix] = [100000.0, 100000.0]
        record["curves"]["HOLD_SPY" + suffix] = [100000.0, 100000.0]
        record["curves"]["HOLD_QQQ" + suffix] = [100000.0, 100000.0]
        record["fills"][mode] = []
        record["raises"][mode] = []
        record["cancels"][mode] = []
        for control in ("HOLD_STOCK", "HOLD_SPY", "HOLD_QQQ"):
            record["annual"].append({**annual[0], "mode": control + suffix, "partial_year": False})
    for control in ("HOLD_STOCK_25", "HOLD_SPY_25", "HOLD_QQQ_25"):
        record["annual"].append({**annual[0], "mode": control, "partial_year": False})
        record["rows"].append({**rows[0], "mode": control})

    stocks = tmp_path / "stocks"
    stocks.mkdir()
    (stocks / "AAA.json.gz").write_bytes(gzip.compress(json.dumps(record).encode(), mtime=0))
    (tmp_path / "manifest.json").write_text(json.dumps({
        "status": "complete",
        "requested": ["AAA"],
        "source_identity": identity,
    }))
    report.build(tmp_path)
    published = pd.read_csv(tmp_path / "annual-continuous-results.csv")
    assert set(published.partial_year) == {True}
    assert set(published.return_pct) == {0.0}
    comparisons = pd.read_csv(tmp_path / "annual-comparisons.csv")
    assert set(comparisons.partial_year) == {True}
    summary = pd.read_csv(tmp_path / "annual-summary.csv")
    assert set(summary.includes_partial_year) == {True}
    stored = json.loads(gzip.decompress((stocks / "AAA.json.gz").read_bytes()))
    assert stored["annual"][0]["partial_year"] is False
