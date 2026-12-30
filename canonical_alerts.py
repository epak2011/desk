"""Shared inputs and freshness policy for API alerts and the daily digest.

Freshness policy ``session-alerts-v1``:
- A timestamp must be present, parseable, timezone-aware and not in the future.
- Crypto (-USD, -USDT) is current for 60 minutes.
- During an NYSE session, equities are current for 30 minutes.
- Outside a session, equities are current when captured no earlier than 30
  minutes before the latest NYSE close. The NYSE calendar supplies holidays
  and early closes.
- The decision receipt and the market snapshot that supplies the price must
  both be current. Explicit data-trust failures still veto price alerts.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import lru_cache

import attention_engine
import market_freshness

POLICY_VERSION = "session-alerts-v1"
OPEN_MAX_AGE = timedelta(minutes=30)
CONTINUOUS_MAX_AGE = timedelta(minutes=60)
CLOSE_GRACE = timedelta(minutes=30)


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


def describe_daily_observation(ticker, index, *, now=None):
    """Keep a provider daily bar's SESSION label; never invent a quote instant."""
    if len(index) == 0 or not isinstance(index[-1], datetime):
        return None
    stamp = index[-1]
    return {"version": "daily-bar-observation-v1", "interval": "1d",
            "session": stamp.date().isoformat(), "timestamp_kind": "session_label",
            "provider_label": stamp.isoformat(),
            "provider_timezone": str(stamp.tzinfo) if stamp.tzinfo else None,
            "retrieved_at": (now or datetime.now(timezone.utc)).isoformat()}


def price_observation_freshness(ticker, observation, *, now=None):
    """Validate a daily session and separate retrieval time, not a synthetic close time."""
    current = now or datetime.now(timezone.utc)
    observation = observation if isinstance(observation, dict) else {}
    if observation.get("version") != "daily-bar-observation-v1" or observation.get("interval") != "1d" or observation.get("timestamp_kind") != "session_label":
        return {"fresh": False, "reason": "daily observation provenance missing", "policy": POLICY_VERSION}
    try:
        session_day = datetime.fromisoformat(str(observation.get("session"))).date()
    except (ValueError, TypeError):
        return {"fresh": False, "reason": "daily session missing or invalid", "policy": POLICY_VERSION}
    retrieved = freshness(ticker, observation.get("retrieved_at"), now=current)
    if not retrieved["fresh"]:
        return retrieved
    if market_freshness.is_continuous_market(ticker):
        expected = current.astimezone(timezone.utc).date()
    else:
        calendar = _calendar()
        local_day = current.astimezone(market_freshness.MARKET_TZ).date()
        try:
            session = calendar.date_to_session(local_day.isoformat(), direction="previous")
            if current < calendar.session_open(session).to_pydatetime():
                session = calendar.previous_session(session)
            expected = session.date()
        except (ValueError, KeyError, IndexError):
            return {"fresh": False, "reason": "outside exchange calendar", "policy": POLICY_VERSION}
    return {"fresh": session_day == expected,
            "reason": "latest provider daily session with separately current retrieval" if session_day == expected else "provider daily session is not current",
            "session": session_day.isoformat(), "expected_session": expected.isoformat(),
            "policy": POLICY_VERSION, "exact_quote_timestamp_available": False}


def _dict(value):
    return value if isinstance(value, dict) else {}


def rows(tickers, *, rules, markets, now=None):
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    out = []
    for ticker in tickers:
        rule = _dict(rules.get(ticker))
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
        sources = [receipt.get("captured_at")]
        if market_price:
            sources.append(market.get("updated_at") or market.get("data_as_of"))
        source_as_of = _dict(receipt.get("input_snapshot")).get("source_as_of")
        # Either an explicit observation instant or honest daily-session provenance
        # is required. Capture/retrieval time alone cannot make an old bar current.
        input_snapshot = _dict(receipt.get("input_snapshot"))
        provenance = input_snapshot.get("price_observation")
        source_current = (freshness(ticker, source_as_of, now=current)["fresh"] if source_as_of else
                          price_observation_freshness(ticker, provenance, now=current)["fresh"])
        market_source_current = True
        if market_price:
            market_source = market.get("data_as_of") or market.get("source_as_of")
            market_observation = market.get("price_observation")
            if market_source or market_observation:
                market_source_current = (freshness(ticker, market_source, now=current)["fresh"] if market_source else
                                         price_observation_freshness(ticker, market_observation, now=current)["fresh"])
            else:
                # An explicit receipt observation may also date a matching stored price.
                market_source_current = bool(source_as_of) and market_price == receipt.get("price")
        current_data = source_current and market_source_current and all(freshness(ticker, source, now=current)["fresh"] for source in sources)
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
