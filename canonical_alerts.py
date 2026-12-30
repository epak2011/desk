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
        # Receipt creation time alone cannot date its fallback price.
        # Missing source provenance fails closed until a new observed input is stored.
        sources.append(source_as_of)
        current_data = all(freshness(ticker, source, now=current)["fresh"] for source in sources)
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
