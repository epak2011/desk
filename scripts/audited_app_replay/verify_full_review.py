"""Offline hash, ledger, and annual-flag checks for a completed replay.

This does not regenerate signals or download prices. It fails if a required
file is missing or a hash does not match.
"""
import argparse, gzip, hashlib, json, sys
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]
import validation_backtest as adapter
from report import nyse_partial_year
from verify import verify_account


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_record(path):
    return json.loads(gzip.decompress(Path(path).read_bytes()))


def verify_hashes(data, qqq, prior, out):
    data, qqq, prior, out = map(Path, (data, qqq, prior, out))
    manifest = json.loads((out / "manifest.json").read_text())
    if manifest.get("status") != "complete":
        raise ValueError("Run manifest is not complete")
    provider_manifest_path = data / "manifest.json"
    provider_manifest = json.loads(provider_manifest_path.read_text())["files"]
    spy = data / "provider" / "SPY.csv"
    mismatches = []
    if sha(provider_manifest_path) != manifest["source_manifest_sha256"]:
        mismatches.append("manifest.json")
    if sha(spy) != provider_manifest["SPY"]["sha256"]:
        mismatches.append("SPY.csv")
    if sha(qqq) != manifest["qqq_provider"]["sha256"] or sha(qqq) != manifest["source_identity"]["matched_qqq_provider_sha256"]:
        mismatches.append("QQQ.csv")
    checked = 0
    for ticker, meta in provider_manifest.items():
        source = data / "provider" / f"{ticker}.csv"
        if "sha256" not in meta:
            if source.exists():
                mismatches.append(ticker + " unexpected file")
            continue
        if not source.exists():
            mismatches.append(ticker + " missing")
        elif sha(source) != meta["sha256"]:
            mismatches.append(ticker)
    for ticker in manifest["requested"]:
        record = load_record(out / "stocks" / f"{ticker}.json.gz")
        source = data / "provider" / f"{ticker}.csv"
        if record["status"] != "included":
            continue
        if not source.exists():
            mismatches.append(ticker + " missing")
            continue
        digest = sha(source)
        if ticker not in provider_manifest or digest != provider_manifest[ticker]["sha256"] or digest != record.get("source_sha256"):
            mismatches.append(ticker)
        if record.get("spy_sha256") not in (None, sha(spy)):
            mismatches.append(ticker + " SPY")
        if record.get("qqq_sha256") not in (None, sha(qqq)):
            mismatches.append(ticker + " QQQ")
        if record.get("source_manifest_sha256") not in (None, sha(provider_manifest_path)):
            mismatches.append(ticker + " manifest")
        tape = prior / "tapes-app50" / f"{ticker}.jsonl.gz"
        if record.get("prior_tape_sha256"):
            if not tape.exists() or sha(tape) != record["prior_tape_sha256"]:
                mismatches.append(ticker + " tape")
        checked += 1
    if mismatches:
        raise ValueError("Hash mismatch: " + ", ".join(mismatches))
    return {"included_checked": checked, "spy_sha256": sha(spy), "qqq_sha256": sha(qqq), "manifest_sha256": sha(provider_manifest_path)}


def verify_ledger(data, out):
    data, out = Path(data), Path(out)
    manifest = json.loads((out / "manifest.json").read_text())
    calendar = adapter.load_provider(data / "provider" / "SPY.csv").index
    paths = 0
    marks = 0
    for ticker in manifest["requested"]:
        record = load_record(out / "stocks" / f"{ticker}.json.gz")
        if record["status"] != "included":
            continue
        nominal, _ = adapter.prepare_frame(adapter.load_provider(data / "provider" / f"{ticker}.csv"))
        seed = str(calendar[calendar.get_loc(pd.Timestamp(record["dates"][0])) - 1].date())
        for mode in record["fills"]:
            marks += verify_account(record, mode, nominal, seed=seed)
            paths += 1
    return {"account_paths": paths, "daily_account_marks": marks}


def verify_annual_flags(out):
    out = Path(out)
    path = out / "annual-continuous-results.csv"
    if not path.exists():
        raise ValueError("annual-continuous-results.csv is missing")
    annual = pd.read_csv(path)
    bad = []
    for row in annual.itertuples():
        expected = nyse_partial_year(row.start, row.end)
        if bool(row.partial_year) != expected:
            bad.append(f"{row.ticker}:{row.mode}:{row.year}")
    if bad:
        raise ValueError("Annual flag mismatch: " + ", ".join(bad[:8]))
    return {"annual_rows": int(len(annual)), "partial_rows": int(annual.partial_year.sum())}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--qqq", type=Path, required=True)
    parser.add_argument("--prior", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = {
        "hashes": verify_hashes(args.data, args.qqq, args.prior, args.out),
        "ledger": verify_ledger(args.data, args.out),
        "annual_flags": verify_annual_flags(args.out),
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
