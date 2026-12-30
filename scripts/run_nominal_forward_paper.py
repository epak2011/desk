"""Run a separately registered forward-paper protocol with nominal split accounting.

Usage: python scripts/run_nominal_forward_paper.py research/<new-protocol>.json
This runner is not scheduled. It writes its own status key and leaves the
frozen forward-paper ledger and its published report untouched.

Signals come from the legacy ``tactical.compute`` named in
``nominal_paper_accounting.SIGNAL_ENGINE``. They do not claim parity with the
current app.
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import backend_layer as backend
import forward_paper as paper
import nominal_paper_accounting as nominal
import tactical

STATUS_KEY = "nominal_forward_paper_performance"


def publish(cur, report):
    report["generated_at"] = datetime.now(timezone.utc).isoformat()
    cur.execute("INSERT INTO engine_review_status (key,payload,updated_at) VALUES (%s,%s::jsonb,NOW()) "
                "ON CONFLICT (key) DO UPDATE SET payload=EXCLUDED.payload,updated_at=NOW()",
                (STATUS_KEY, backend.json_dumps(report)))


def fetch(symbol, start, now):
    import pandas as pd
    import yfinance as yf
    # Fetch through today so a split published after the ledger cutoff is undone.
    frame = yf.Ticker(symbol).history(start=start, end=(now.date() + timedelta(days=1)).isoformat(),
                                      auto_adjust=False, actions=True, raise_errors=True)
    if frame.empty:
        raise ValueError("Required raw history unavailable: " + symbol)
    frame.index = pd.DatetimeIndex([pd.Timestamp(d.date()) for d in frame.index])
    return frame


def capture(spec, provider, latest, observed_at):
    adjusted = {}
    for symbol, frame in provider.items():
        frame = frame.loc[:latest]
        factor = frame["Adj Close"] / frame["Close"]
        adj = frame.copy()
        for col in ("Open", "High", "Low", "Close"):
            adj[col] = frame[col] * factor
        adjusted[symbol] = adj
    captured = {}
    for symbol in spec["universe"]:
        frame = adjusted[symbol]
        if len(frame) < 200:
            raise ValueError("Insufficient technical warm-up: " + symbol)
        state = tactical.apply_extension_execution_overlay(tactical.compute(frame, adjusted["SPY"]) or {})
        if not state or not state.get("action"):
            raise ValueError("No current rule decision: " + symbol)
        close = float(nominal.nominal_prices(provider[symbol]).loc[latest, "Close"])
        scale = close / float(frame.Close.iloc[-1])
        captured[symbol] = {"action": state["action"], "observed_at": observed_at,
                            **{k: float(state[k]) * scale if isinstance(state.get(k), (int, float)) else None
                               for k in ("stop", "ma50", "ma200")}}
    return captured


def main(spec_path):
    spec = json.loads(Path(spec_path).read_text())
    nominal.verify(spec, ROOT)
    now = datetime.now(timezone.utc)
    eastern = now.astimezone(paper.ET)
    cutoff = eastern.date() + timedelta(days=1) if eastern.hour >= 18 else eastern.date()
    if cutoff.isoformat() <= spec["starts_on"]:
        with backend.db_connection() as conn:
            with conn.cursor() as cur:
                publish(cur, nominal.summary(spec, []))
        print(json.dumps({"status": "scheduled", "starts_on": spec["starts_on"]}))
        return
    if eastern.hour < 18 and eastern.weekday() < 5:
        print(json.dumps({"status": "waiting_for_settled_close", "no_observations_backfilled": True}))
        return
    start = str(datetime.fromisoformat(spec["starts_on"]).date() - timedelta(days=450))
    provider = {s: fetch(s, start, eastern) for s in sorted(set(spec["universe"]) | {"SPY", "QQQ", "SGOV"})}
    through = (cutoff - timedelta(days=1)).isoformat()
    sessions = provider["SPY"].loc[spec["starts_on"]:through].index
    if len(sessions) == 0:
        print(json.dumps({"status": "no_completed_market_session"}))
        return
    latest = sessions[-1]
    if paper.latest_bar_is_stale(latest.date(), eastern.date()):
        raise ValueError("Benchmark source stale; preserve prior ledger.")
    captured = capture(spec, provider, latest, now.isoformat())
    with backend.db_connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", (775111,))
                cur.execute("CREATE TABLE IF NOT EXISTS forward_paper_days (protocol_id TEXT NOT NULL,session DATE NOT NULL,payload JSONB NOT NULL,PRIMARY KEY(protocol_id,session))")
                cur.execute("CREATE TABLE IF NOT EXISTS forward_paper_signals (protocol_id TEXT NOT NULL,session DATE NOT NULL,payload JSONB NOT NULL,PRIMARY KEY(protocol_id,session))")
                cur.execute("INSERT INTO forward_paper_signals (protocol_id,session,payload) VALUES (%s,%s,%s::jsonb) ON CONFLICT DO NOTHING",
                            (spec["protocol_id"], str(latest.date()), backend.json_dumps(captured)))
                cur.execute("SELECT session,payload FROM forward_paper_signals WHERE protocol_id=%s ORDER BY session", (spec["protocol_id"],))
                signals = {str(day): payload for day, payload in cur.fetchall()}
                cur.execute("SELECT payload FROM forward_paper_days WHERE protocol_id=%s ORDER BY session", (spec["protocol_id"],))
                days = [row[0] for row in cur.fetchall()]
                for day in nominal.catch_up(spec, provider, signals, days, recorded_at=now.isoformat(), through=through):
                    cur.execute("INSERT INTO forward_paper_days (protocol_id,session,payload) VALUES (%s,%s,%s::jsonb)",
                                (spec["protocol_id"], day["session"], backend.json_dumps(day)))
                    days.append(day)
                missing = sum(day.get("missing_observations", 0) for day in days)
                report = nominal.summary(spec, days, missing_observations=missing)
                publish(cur, report)
    print(json.dumps({k: report[k] for k in ("status", "completed_sessions", "universe_count", "missing_observations", "rows")}))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python scripts/run_nominal_forward_paper.py <protocol.json>")
    main(sys.argv[1])
