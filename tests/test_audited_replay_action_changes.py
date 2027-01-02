"""Prior-tape action changes include the seed session and every sample session."""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts/audited_app_replay"), str(ROOT / "tests")]

import run as replay
from test_audited_app_replay_adversarial import flat_tree, load_result, rewrite_tape, run_worker, write_prior_tape


def short_history_tree(tmp_path):
    data, prior, out, qqq, _ = flat_tree(tmp_path, end="2021-01-08")
    # Replace the long fixture calendar with a window under 200 bars so the
    # seed and sample sessions are recomputed rather than reused.
    index = pd.bdate_range("2020-11-02", "2021-01-08")
    from test_audited_app_replay_adversarial import sha, write_provider
    import json
    import numpy as np

    stock = np.full(len(index), 100.0)
    write_provider(data / "provider" / "AAA.csv", index, stock, stock)
    write_provider(data / "provider" / "SPY.csv", index, stock, stock)
    write_provider(qqq, index, stock, stock)
    (data / "manifest.json").write_text(json.dumps({
        "files": {
            "AAA": {"sha256": sha(data / "provider" / "AAA.csv")},
            "SPY": {"sha256": sha(data / "provider" / "SPY.csv")},
        }
    }))
    return data, prior, out, qqq, index


def test_seed_and_sample_action_changes_are_both_counted(tmp_path, monkeypatch):
    data, prior, _out, qqq, _ = short_history_tree(tmp_path)

    def baseline_native(stock, bench, day):
        price = float(stock.Close.iloc[-1])
        return {
            "action": "insufficient_history",
            "price": price,
            "stop": None,
            "t1": None,
            "ma20": price,
            "ma50": price,
            "ma200": None,
            "rsi14": 50.0,
            "setup_score": None,
            "rs": None,
            "entry_size": None,
            "history": {"status": "insufficient"},
            "rs_alignment_version": "date-aligned-rs-v1",
        }

    monkeypatch.setattr(replay, "native", baseline_native)
    # Rebuild the tape from the patched native state so an unchanged tape counts zero.
    rows, seed, dates = write_prior_tape(data, prior)
    assert rows[0][2] < 200
    seed_stamp = str(seed.date())
    sample_stamp = str(dates[1].date())
    unchanged = tmp_path / "unchanged"
    assert run_worker(data, prior, unchanged, qqq)["status"] == "included"
    baseline = load_result(unchanged)
    assert baseline["action_changes_from_prior_tape"] == 0

    def alter(stamp, saved):
        if stamp in {seed_stamp, sample_stamp}:
            saved["action"] = "hold_off"
        return saved

    rewrite_tape(prior, rows, alter)
    changed_dir = tmp_path / "changed"
    assert run_worker(data, prior, changed_dir, qqq)["status"] == "included"
    changed = load_result(changed_dir)
    assert changed["action_changes_from_prior_tape"] == 2
    assert changed["curves"]["APP_FIXED"] == baseline["curves"]["APP_FIXED"]
    assert changed["fills"] == baseline["fills"]

    def seed_only(stamp, saved):
        if stamp == seed_stamp:
            saved["action"] = "hold_off"
        return saved

    rewrite_tape(prior, rows, seed_only)
    seed_dir = tmp_path / "seed-only"
    assert run_worker(data, prior, seed_dir, qqq)["status"] == "included"
    seed_only_result = load_result(seed_dir)
    assert seed_only_result["action_changes_from_prior_tape"] == 1
    assert seed_stamp not in seed_only_result["dates"]
    assert seed_only_result["curves"]["APP_FIXED"] == baseline["curves"]["APP_FIXED"]
