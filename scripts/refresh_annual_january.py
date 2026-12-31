"""Idempotent year-end ranking job. Free data only; no emails, AI or trading calls."""
import json
import os
import urllib.error
import sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import annual_january as annual
import annual_january_sources as sources


def report(result):
    print(json.dumps(result))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as handle:
            handle.write(f"## January {result['year']} selections\n\nStatus: **{result['status']}**. No trading or email actions.\n")


def main():
    now = datetime.now(timezone.utc)
    year = annual.target_year(now)
    d = annual.dates(year)
    if now < datetime.fromisoformat(d["publish_after"]):
        report({"year": year, "status": "scheduled", **d})
        return
    if annual.load(year):
        report({"year": year, "status": "already_published"})
        return
    try:
        membership = annual.load_universe(year)
        if membership is None:
            membership = sources.universe(d["ranked_as_of"])
            annual.save_universe(year, membership)
            membership = annual.load_universe(year)
        prices = sources.prices(membership["symbols"], d["baseline_date"], d["ranked_as_of"])
        payload = annual.rank(year, membership, prices, now)
    except (ValueError, urllib.error.URLError, TimeoutError):
        # Expected source lag is pending, not a broken scheduler or a partial list.
        report({"year": year, "status": "pending", "reason": "Year-end membership or prices are not yet fully verified"})
        return
    annual.save(payload)
    report({"year": year, "status": "ready", "top5": payload["rankings"][:5]})


if __name__ == "__main__":
    main()
