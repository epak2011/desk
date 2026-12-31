"""Versioned, read-only annual selection publication; never places trades or edits replays."""
import copy
import json
import logging
import math
from functools import lru_cache
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import exchange_calendars as xcals

PROTOCOL = "january-ltm-total-return-v1"
ET = ZoneInfo("America/New_York")
log = logging.getLogger(__name__)


@lru_cache(maxsize=8)
def dates(year):
    if not 2026 <= year <= 2100:
        raise ValueError("Unsupported selection year")
    cal = xcals.get_calendar("XNYS", start=f"{year-2}-12-01", end=f"{year}-02-05")
    baseline = cal.sessions_in_range(f"{year-2}-12-01", f"{year-2}-12-31")[-1]
    formation = cal.sessions_in_range(f"{year-1}-12-01", f"{year-1}-12-31")[-1]
    entry = cal.sessions_in_range(f"{year}-01-01", f"{year}-01-31")[0]
    return {"baseline_date": str(baseline.date()), "ranked_as_of": str(formation.date()),
            "planned_entry_date": str(entry.date()),
            "publish_after": (cal.session_close(formation).to_pydatetime() + timedelta(hours=2)).isoformat()}


def target_year(now):
    local = now.astimezone(ET)
    return local.year + (local.month == 12)


def rank(year, universe, prices, now):
    """Require exact year-end bars for every constituent, or a verified partial-history exclusion."""
    d = dates(year)
    if now < datetime.fromisoformat(d["publish_after"]):
        raise ValueError("Year-end prices are not final yet")
    symbols = universe["symbols"]
    if universe["as_of"] != d["ranked_as_of"] or not 500 <= len(symbols) <= 510 or len(set(symbols)) != len(symbols):
        raise ValueError("A complete, dated year-end universe is required")
    eligible, excluded, unresolved = [], [], []
    for ticker in sorted(symbols):
        item = prices.get(ticker, {})
        first = item.get("first_trade_date")
        if first and d["baseline_date"] < first <= d["ranked_as_of"]:
            excluded.append({"ticker": ticker, "reason": "incomplete_prior_year_history"})
            continue
        observations = item.get("adjusted_closes", {})
        a, b = observations.get(d["baseline_date"]), observations.get(d["ranked_as_of"])
        if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0 for x in (a, b)):
            unresolved.append(ticker)
            continue
        gain = (b / a - 1) * 100
        if b >= a * 3:
            excluded.append({"ticker": ticker, "reason": "prior_year_gain_at_least_200_pct", "prior_year_return_pct": gain})
        else:
            eligible.append({"ticker": ticker, "prior_year_return_pct": gain})
    if unresolved:
        raise ValueError(f"Unresolved year-end prices: {len(unresolved)} constituents")
    eligible.sort(key=lambda r: (-r["prior_year_return_pct"], r["ticker"]))
    if len(eligible) < 5:
        raise ValueError("Fewer than five eligible stocks")
    return {"protocol": PROTOCOL, "year": year, "status": "ready", **d,
            "published_at": now.isoformat(), "universe": copy.deepcopy(universe),
            "price_source": "Yahoo Finance adjusted daily closes (splits and distributions included)",
            "eligible_count": len(eligible), "excluded": excluded, "rankings": eligible,
            "price_observations": {t: {"baseline": prices.get(t, {}).get("adjusted_closes", {}).get(d["baseline_date"]),
                                        "formation": prices.get(t, {}).get("adjusted_closes", {}).get(d["ranked_as_of"]),
                                        "first_trade_date": prices.get(t, {}).get("first_trade_date")} for t in symbols}}


def load(year):
    import backend_layer as backend
    with backend.db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.strategy_annual_selections')")
            if cur.fetchone()[0] is None:
                return None
            cur.execute("SELECT payload FROM strategy_annual_selections WHERE protocol=%s AND selection_year=%s", (PROTOCOL, year))
            row = cur.fetchone()
    return row[0] if row else None


def save(payload):
    """First validated publication wins. Retries cannot silently replace a list."""
    import backend_layer as backend
    with backend.db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("CREATE TABLE IF NOT EXISTS strategy_annual_selections (protocol TEXT NOT NULL, selection_year INTEGER NOT NULL, payload JSONB NOT NULL, published_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), PRIMARY KEY(protocol, selection_year))")
            cur.execute("ALTER TABLE strategy_annual_selections ENABLE ROW LEVEL SECURITY")
            cur.execute("INSERT INTO strategy_annual_selections (protocol, selection_year, payload) VALUES (%s,%s,%s::jsonb) ON CONFLICT DO NOTHING", (PROTOCOL, payload["year"], json.dumps(payload, allow_nan=False)))
        conn.commit()


def public_status(now=None, reader=load):
    now = now or datetime.now(timezone.utc)
    year = target_year(now)
    d = dates(year)
    local = now.astimezone(ET)
    status = "scheduled" if now < datetime.fromisoformat(d["publish_after"]) else "pending"
    result = {"protocol": PROTOCOL, "year": year, "status": status, **d,
              "checked_at": now.isoformat(), "notification_active": local.month == 1 and local.day <= 14,
              "top1": [], "top3": [], "top5": [],
              "note": "Annual research selections, not trade executions. Historical comparison dates and returns are updated separately."}
    try:
        saved = reader(year)
        if saved:
            rows = saved["rankings"]
            valid = (saved["protocol"] == PROTOCOL and saved["year"] == year and saved["status"] == "ready"
                     and saved["ranked_as_of"] == d["ranked_as_of"] and saved["planned_entry_date"] == d["planned_entry_date"]
                     and saved["universe"]["as_of"] == d["ranked_as_of"] and len(rows) >= 5
                     and 500 <= len(saved["universe"]["symbols"]) <= 510
                     and saved["eligible_count"] == len(rows)
                     and len(rows) + len(saved["excluded"]) == len(saved["universe"]["symbols"])
                     and all(isinstance(r["ticker"], str) and math.isfinite(r["prior_year_return_pct"]) and r["prior_year_return_pct"] < 200 for r in rows)
                     and len({r["ticker"] for r in rows}) == len(rows)
                     and rows == sorted(rows, key=lambda r: (-r["prior_year_return_pct"], r["ticker"]))
                     and datetime.fromisoformat(d["publish_after"]) <= datetime.fromisoformat(saved["published_at"]) <= now)
            if not valid:
                raise ValueError("Invalid stored annual publication")
            result.update(status="ready", published_at=saved["published_at"],
                          top1=rows[:1], top3=rows[:3], top5=rows[:5], eligible_count=saved["eligible_count"],
                          universe_count=len(saved["universe"]["symbols"]), excluded_count=len(saved["excluded"]),
                          universe_source=saved["universe"]["source"], price_source=saved["price_source"])
    except Exception:
        log.warning("Annual January publication is temporarily unavailable", exc_info=True)
        result["status"] = "unavailable"
    return result


def load_universe(year):
    import backend_layer as backend
    with backend.db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.strategy_annual_universes')")
            if cur.fetchone()[0] is None:
                return None
            cur.execute("SELECT payload FROM strategy_annual_universes WHERE protocol=%s AND selection_year=%s", (PROTOCOL, year))
            row = cur.fetchone()
    return row[0] if row else None


def save_universe(year, universe):
    # Capture the dated constituent evidence before the official daily file rolls forward.
    if universe["as_of"] != dates(year)["ranked_as_of"]:
        raise ValueError("Wrong universe date")
    import backend_layer as backend
    with backend.db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("CREATE TABLE IF NOT EXISTS strategy_annual_universes (protocol TEXT NOT NULL, selection_year INTEGER NOT NULL, payload JSONB NOT NULL, PRIMARY KEY(protocol, selection_year))")
            cur.execute("ALTER TABLE strategy_annual_universes ENABLE ROW LEVEL SECURITY")
            cur.execute("INSERT INTO strategy_annual_universes (protocol, selection_year, payload) VALUES (%s,%s,%s::jsonb) ON CONFLICT DO NOTHING", (PROTOCOL, year, json.dumps(universe, allow_nan=False)))
        conn.commit()
