"""Versioned saved research snapshots. Public reads never collect prices or run jobs."""
import copy
import gzip
import hashlib
import json
import math
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import exchange_calendars as xcals


@lru_cache(maxsize=64)
def calendar(year):
    return xcals.get_calendar("XNYS", start=f"{year-1}-01-01", end=f"{year+1}-02-01")


def completed_session(now=None):
    now = now or datetime.now(timezone.utc)
    cal = calendar(now.year)
    # A two-hour buffer lets closing adjustments settle; also respects early closes.
    sessions = cal.sessions_in_range((now-timedelta(days=10)).date().isoformat(), now.date().isoformat())
    return next(str(day.date()) for day in reversed(sessions) if cal.session_close(day).to_pydatetime()+timedelta(hours=2) <= now)


_cache = {}

def read(key):
    import backend_layer as backend
    if not backend.database_url():
        return None
    cached = _cache.get(key)
    if cached and time.monotonic()-cached[0] < 120:
        return copy.deepcopy(cached[1])
    try:
        with backend.db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.strategy_research_latest')")
                if cur.fetchone()[0] is None:
                    return None
                cur.execute("SELECT payload, sha256 FROM strategy_research_latest WHERE study_key=%s", (key,))
                row = cur.fetchone()
        if row is None:
            return None
        raw = bytes(row[0])
        if hashlib.sha256(raw).hexdigest() != row[1]:
            raise ValueError("Snapshot digest mismatch")
        payload = json.loads(gzip.decompress(raw))
        _cache[key] = (time.monotonic(), payload)
        return copy.deepcopy(payload)
    except Exception:
        # Callers retain frozen evidence or show a safe unavailable state.
        return None


def _tables(cur):
    cur.execute("CREATE TABLE IF NOT EXISTS strategy_research_latest (study_key TEXT PRIMARY KEY, data_through DATE NOT NULL, payload BYTEA NOT NULL, sha256 TEXT NOT NULL, metadata JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())")
    cur.execute("CREATE TABLE IF NOT EXISTS strategy_research_versions (study_key TEXT NOT NULL, sha256 TEXT NOT NULL, data_through DATE NOT NULL, payload BYTEA NOT NULL, metadata JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), PRIMARY KEY(study_key,sha256))")
    cur.execute("CREATE TABLE IF NOT EXISTS strategy_research_attempts (study_key TEXT PRIMARY KEY, status TEXT NOT NULL, checked_at TIMESTAMPTZ NOT NULL, expected_session DATE NOT NULL)")
    for table in ('strategy_research_latest','strategy_research_versions','strategy_research_attempts'):
        cur.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')


def publish(key, payload, metadata):
    import backend_layer as backend
    raw=gzip.compress(json.dumps(payload, allow_nan=False, separators=(",", ":")).encode(),mtime=0)
    digest=hashlib.sha256(raw).hexdigest()
    meta={**metadata,"sha256":digest}
    with backend.db_connection() as conn:
        with conn.cursor() as cur:
            _tables(cur)
            cur.execute("INSERT INTO strategy_research_versions(study_key,sha256,data_through,payload,metadata) VALUES(%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING",(key,digest,meta["data_through"],raw,json.dumps(meta)))
            cur.execute("INSERT INTO strategy_research_latest(study_key,data_through,payload,sha256,metadata) VALUES(%s,%s,%s,%s,%s::jsonb) ON CONFLICT(study_key) DO UPDATE SET data_through=EXCLUDED.data_through,payload=EXCLUDED.payload,sha256=EXCLUDED.sha256,metadata=EXCLUDED.metadata,updated_at=NOW() WHERE EXCLUDED.data_through >= strategy_research_latest.data_through",(key,meta["data_through"],raw,digest,json.dumps(meta)))
        conn.commit()
    _cache.pop(key,None)


def attempt(key,status,expected,now=None):
    import backend_layer as backend
    now=now or datetime.now(timezone.utc)
    with backend.db_connection() as conn:
        with conn.cursor() as cur:
            _tables(cur)
            cur.execute("INSERT INTO strategy_research_attempts(study_key,status,checked_at,expected_session) VALUES(%s,%s,%s,%s) ON CONFLICT(study_key) DO UPDATE SET status=EXCLUDED.status,checked_at=EXCLUDED.checked_at,expected_session=EXCLUDED.expected_session",(key,status,now,expected))
        conn.commit()


def status(now=None):
    import backend_layer as backend
    now=now or datetime.now(timezone.utc)
    expected=completed_session(now)
    studies={k:{"status":"not_refreshed","data_through":None} for k in ("funds","january")}
    try:
        if backend.database_url():
            with backend.db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT to_regclass('public.strategy_research_latest'),to_regclass('public.strategy_research_attempts')")
                    tables=cur.fetchone()
                    if tables[0]:
                        cur.execute("SELECT study_key, metadata FROM strategy_research_latest")
                        for key,meta in cur.fetchall():
                            if key in studies:
                                studies[key]={**meta,"status":"current" if meta["data_through"]>=expected else "behind"}
                    if tables[1]:
                        cur.execute("SELECT study_key,status,checked_at FROM strategy_research_attempts")
                        for key,state,checked in cur.fetchall():
                            if key in studies:
                                studies[key].update(last_attempt=state,last_checked=checked.isoformat())
    except Exception:
        for item in studies.values(): item["status"]="unavailable"
    return {"schema_version":1,"checked_at":now.isoformat(),"expected_session":expected,"studies":studies,
            "note":"Latest verified closing data. Archived studies keep their own dates; page refresh does not generate research."}


def validate_prices(data):
    if data["tickers"] != ["SPY","QQQ","SPXL","TQQQ"] or data["dates"] != sorted(set(data["dates"])) or len(data["dates"])!=len(data["prices"]) or len(data["dates"])<2:
        raise ValueError("Invalid fund coverage")
    if data["start"] != data["dates"][0] or data["end"] != data["dates"][-1]: raise ValueError("Invalid fund endpoints")
    if any(len(row)!=4 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) or x<=0 for x in row) for row in data["prices"]): raise ValueError("Invalid adjusted price")
    return data
