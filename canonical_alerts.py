"""Shared inputs and freshness policy for API alerts and the daily digest.

Freshness policy ``session-alerts-v1``:
- A timestamp must be present, parseable, timezone-aware and not in the future.
- Crypto (-USD, -USDT) is current for 60 minutes.
- During an NYSE session, equities are current for 30 minutes.
- Outside a session, equities are current when captured no earlier than 30
  minutes before the latest NYSE close. The NYSE calendar supplies holidays
  and early closes.
- The receipt's capture time must be current, and the receipt must carry the
  provenance of its source prices. When a market snapshot supplies the price,
  that snapshot needs its own provenance too.
- Provenance is either an exact observation timestamp, judged by the rules
  above, or a date-only daily bar label plus the separate time it was
  retrieved. The retrieval time must pass the rules above. An equity bar must
  be from the NYSE session in progress or, outside a session, the latest
  completed session. A crypto bar must be from the UTC day it was retrieved.
- The snapshot's ``updated_at`` is not used because storage fills it in. Rows
  without provenance raise no price alerts until the normal market refresh
  collects them again.
- The worker applies the same session check to the ticker's bar and to the
  SPY bar, which always follows the NYSE calendar, and marks the receipt
  non-executable when either is stale or missing.
- Explicit data-trust failures still veto price alerts.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

import attention_engine
import market_freshness
import missing_history

POLICY_VERSION = "session-alerts-v1"
OPEN_MAX_AGE = timedelta(minutes=30)
CONTINUOUS_MAX_AGE = timedelta(minutes=60)
CLOSE_GRACE = timedelta(minutes=30)
BENCHMARK = "SPY"
BENCHMARK_FIELD = "decision_receipt.benchmark_source_bar.date"
STALE_PRICE = "Market price is stale or unavailable."
STALE_BENCHMARK = "Benchmark comparison source is not current."


def timestamp(value):
    if not value:
        return None
    try:
        stamp = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo is not None else None


@lru_cache(maxsize=1)
def _calendar():
    import exchange_calendars
    return exchange_calendars.get_calendar("XNYS")


def freshness(ticker, value, *, now=None):
    current = now or datetime.now(timezone.utc)

    def result(fresh, reason):
        return {"fresh": fresh, "reason": reason, "policy": POLICY_VERSION}

    stamp = timestamp(value)
    if stamp is None:
        return result(False, "timestamp missing or invalid")
    if stamp > current:
        return result(False, "timestamp in the future")
    if market_freshness.is_continuous_market(ticker):
        return result(current - stamp <= CONTINUOUS_MAX_AGE, "continuous market")
    calendar = _calendar()
    day = current.astimezone(market_freshness.MARKET_TZ).date()
    try:
        session = calendar.date_to_session(day.isoformat(), direction="previous")
        opens = calendar.session_open(session).to_pydatetime()
        closes = calendar.session_close(session).to_pydatetime()
        if opens <= current < closes:
            return result(current - stamp <= OPEN_MAX_AGE, "U.S. market open")
        if current < opens:
            closes = calendar.session_close(calendar.previous_session(session)).to_pydatetime()
    except (ValueError, KeyError, IndexError):
        return result(False, "outside the exchange calendar")
    return result(stamp >= closes - CLOSE_GRACE, "last completed U.S. session")


def bar_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _expected_session(current):
    calendar = _calendar()
    day = current.astimezone(market_freshness.MARKET_TZ).date()
    session = calendar.date_to_session(day.isoformat(), direction="previous")
    if current < calendar.session_open(session).to_pydatetime():
        session = calendar.previous_session(session)
    return session.date()


def source_freshness(ticker, source, retrieved_at=None, *, now=None):
    """Judge a price's source provenance without inventing an exact time."""
    current = now or datetime.now(timezone.utc)

    def result(fresh, reason):
        return {"fresh": fresh, "reason": reason, "policy": POLICY_VERSION}

    day = bar_date(source)
    if day is None:
        return freshness(ticker, source, now=current)
    retrieved = freshness(ticker, retrieved_at, now=current)
    if not retrieved["fresh"]:
        return retrieved
    if market_freshness.is_continuous_market(ticker):
        expected = timestamp(retrieved_at).astimezone(timezone.utc).date()
    else:
        try:
            expected = _expected_session(current)
        except (ValueError, KeyError, IndexError):
            return result(False, "outside the exchange calendar")
    if day > expected:
        return result(False, "source bar in the future")
    return result(day == expected, "source bar session")


def _dict(value):
    return value if isinstance(value, dict) else {}


def _bar_source(bar):
    day = bar.get("date")
    return (day if bar_date(day) is not None else None), bar.get("retrieved_at")


def _sources(receipt, market):
    """Map each required provenance field to (value, retrieval time)."""
    captured = receipt.get("captured_at")
    exact = _dict(receipt.get("input_snapshot")).get("source_as_of")
    bar = _dict(receipt.get("source_bar"))
    sources = {"decision_receipt.captured_at": (captured, None)}
    # Receipt creation time alone cannot date its fallback price.
    # Missing source provenance fails closed until a new observed input is stored.
    if exact:
        sources["decision_receipt.input_snapshot.source_as_of"] = (exact, captured)
    if bar or not exact:
        sources["decision_receipt.source_bar.date"] = _bar_source(bar)
    if "benchmark_source_bar" in receipt:
        sources[BENCHMARK_FIELD] = _bar_source(_dict(receipt.get("benchmark_source_bar")))
    if market.get("price") or market.get("last"):
        sources["market_snapshots.source_bar.date"] = _bar_source(_dict(market.get("source_bar")))
    return sources


def bar_current(ticker, bar, *, now=None):
    return source_freshness(ticker, *_bar_source(_dict(bar)), now=now)["fresh"]


def block_stale_sources(trust, ticker, bar, benchmark_bar, *, now=None):
    """Mark decision trust non-executable when a source session is not current."""
    current = now or datetime.now(timezone.utc)
    reasons = []
    if not bar_current(ticker, bar, now=current):
        reasons.append(STALE_PRICE)
        trust = {**trust, "price_age_kind": "stale"}
    if not bar_current(BENCHMARK, benchmark_bar, now=current):
        reasons.append(STALE_BENCHMARK)
        trust = {**trust, "benchmark_source": "stale_or_unavailable"}
    if not reasons:
        return trust
    blocked = [*(trust.get("blocked_reasons") or []), *reasons]
    # The app's blocked banner reads ``issues``.
    return {**trust, "status": "blocked", "executable": False, "blocked_reasons": blocked, "issues": blocked}


def sources_blocked(trust):
    return bool({STALE_PRICE, STALE_BENCHMARK} & set(_dict(trust).get("blocked_reasons") or []))


def _usable(value, retrieved_at):
    if bar_date(value) is not None:
        return timestamp(retrieved_at) is not None
    return timestamp(value) is not None


def needs_collection(tickers, *, rules, markets):
    """Saved rows that lack usable provenance and need a fresh collection."""
    missing = {}
    for ticker in tickers:
        rule, market = _dict(rules.get(ticker)), _dict(markets.get(ticker))
        if not rule and not market:
            continue
        gaps = [name for name, (value, retrieved) in _sources(_dict(rule.get("decision_receipt")), market).items()
                if not _usable(value, retrieved)]
        if gaps:
            missing[ticker] = gaps
    return missing


def rows(tickers, *, rules, markets, now=None):
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    out = []
    for ticker in tickers:
        rule = missing_history.enforce_rule(_dict(rules.get(ticker)))
        market = _dict(markets.get(ticker))
        receipt = _dict(rule.get("decision_receipt"))
        invalidation = _dict(receipt.get("invalidation"))
        monitor = _dict(rule.get("trigger_monitor"))
        trigger = _dict(rule.get("trigger"))
        if not monitor and (rule.get("trigger_fired") or trigger.get("fired")):
            monitor = {"status": "fired", "detail": rule.get("trigger_fired_reason") or trigger.get("fired_reason"),
                       "sessions_ago": trigger.get("sessions_ago")}
        issued = timestamp(receipt.get("captured_at"))
        age_days = (current - issued).total_seconds() / 86400 if issued and issued <= current else None
        market_price = market.get("price") or market.get("last")
        current_data = all(source_freshness(BENCHMARK if name == BENCHMARK_FIELD else ticker,
                                            value, retrieved, now=current)["fresh"]
                           for name, (value, retrieved) in _sources(receipt, market).items())
        profile = _dict(market.get("security_profile"))
        earnings_days = rule.get("earnings_days")
        if earnings_days is None and profile.get("earnings_date"):
            try:
                earnings = datetime.fromisoformat(str(profile["earnings_date"]).replace("Z", "+00:00"))
                earnings_days = (earnings.date() - current.date()).days
            except (TypeError, ValueError):
                pass
        out.append({
            "ticker": ticker,
            "insufficient_history": missing_history.is_insufficient(rule),
            "receipt_age_days": age_days,
            "action": receipt.get("action") or rule.get("action"),
            "price": market_price or receipt.get("price"),
            "invalidation_price": invalidation.get("price"),
            "receipt": receipt,
            "market_fresh": attention_engine.price_data_usable(receipt.get("data_trust") or {},
                                                               market_fresh=current_data),
            "trigger_status": monitor.get("status"),
            "trigger_detail": monitor.get("detail") or _dict(receipt.get("trigger")).get("text"),
            "distance_pct": monitor.get("distance_pct"),
            "trigger_sessions_ago": rule.get("trigger_sessions_ago", monitor.get("sessions_ago")),
            "earnings_days": earnings_days,
        })
    return out


def events(tickers, *, rules, markets, holdings, now=None, logic_alerts=None):
    return attention_engine.build_attention_events(
        rows(tickers, rules=rules, markets=markets, now=now),
        holdings=holdings, logic_alerts=logic_alerts,
    )
