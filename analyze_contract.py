"""Versioned, additive Analyze metadata. Does not change trading rules."""

from __future__ import annotations

import copy
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from collections.abc import Mapping
from zoneinfo import ZoneInfo

VERSION = "analyze-positional-rs-v1"
HOSTED_CLOCK = "latest_downloaded_daily_bar"
RESEARCH_CLOCK = "completed_close_v1"
NY = ZoneInfo("America/New_York")


def utc(value=None):
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("A timezone-aware timestamp is required.")
    return value.astimezone(timezone.utc)


@lru_cache(maxsize=1)
def _calendar():
    import exchange_calendars
    return exchange_calendars.get_calendar("XNYS", start="1990-01-01", end="2035-12-31")


def _market(ticker):
    ticker = str(ticker or "").upper().strip()
    if ticker.endswith(("-USD", "-USDT")):
        return "crypto_utc"
    # The hosted worker is primarily a U.S. equity scanner. Do not apply the
    # U.S. calendar to foreign listings or futures without a known calendar.
    if not ticker or "." in ticker or "=" in ticker:
        return "unknown"
    return "XNYS"


@lru_cache(maxsize=20000)
def _bounds(market, session):
    day = date.fromisoformat(session)
    if market == "crypto_utc":
        start = datetime.combine(day, time(0), tzinfo=timezone.utc)
        return start, start + timedelta(days=1)
    if market != "XNYS":
        return None
    try:
        cal = _calendar()
        if not cal.is_session(session):
            return None
        return cal.session_open(session).to_pydatetime(), cal.session_close(session).to_pydatetime()
    except Exception:
        return None


def _latest_completed(market, now):
    if market == "crypto_utc":
        return (now.astimezone(timezone.utc).date() - timedelta(days=1)).isoformat()
    if market != "XNYS":
        return None
    day = now.astimezone(NY).date()
    for offset in range(15):
        candidate = (day - timedelta(days=offset)).isoformat()
        bounds = _bounds(market, candidate)
        if bounds and bounds[1] <= now:
            return candidate
    return None


def session_freshness(ticker, session, now=None):
    market = _market(ticker)
    try:
        day = date.fromisoformat(str(session))
        current = utc(now)
    except (TypeError, ValueError):
        return "unknown"
    if not _bounds(market, day.isoformat()):
        return "unknown"
    local_day = current.date() if market == "crypto_utc" else current.astimezone(NY).date()
    if day > local_day:
        return "unknown"
    latest = _latest_completed(market, current)
    if latest is None:
        return "unknown"
    return "stale" if day.isoformat() < latest else "fresh"


def bar_date(value, ticker):
    import pandas as pd
    stamp = pd.Timestamp(value)
    if pd.isna(stamp):
        raise ValueError("Missing bar timestamp.")
    if _market(ticker) == "crypto_utc" and stamp.tzinfo is not None:
        stamp = stamp.tz_convert("UTC")
    return stamp, stamp.date().isoformat()


def series_provenance(ticker, history, *, downloaded_at=None, download_started_at=None, provider="yahoo"):
    result = {
        "symbol": str(ticker or "").upper(),
        "provider": provider,
        "interval": "1d",
        "calendar": _market(ticker),
        "bar_timestamp": None,
        "session": None,
        "session_open": None,
        "session_close": None,
        "download_started_at": utc(download_started_at).isoformat() if download_started_at is not None else None,
        "downloaded_at": utc(downloaded_at).isoformat() if downloaded_at is not None else None,
        "bar_state": "unknown",
        "freshness": "unknown",
        "bar_count": 0 if history is None else int(len(history)),
    }
    if history is None or len(history) == 0:
        return result
    try:
        stamp, session = bar_date(history.index[-1], ticker)
    except (TypeError, ValueError, AttributeError):
        return result
    result["bar_timestamp"] = stamp.isoformat()
    result["session"] = session
    bounds = _bounds(result["calendar"], session)
    if bounds:
        result["session_open"] = bounds[0].isoformat()
        result["session_close"] = bounds[1].isoformat()
    observed = download_started_at if download_started_at is not None else downloaded_at
    if observed is not None:
        observed = utc(observed)
        result["freshness"] = session_freshness(ticker, session, observed)
        if bounds:
            local_day = observed.date() if result["calendar"] == "crypto_utc" else observed.astimezone(NY).date()
            if date.fromisoformat(session) <= local_day and observed >= bounds[0]:
                result["bar_state"] = "completed" if observed >= bounds[1] else "unfinished"
    return result


def advisory_size(action, value):
    action = str(action or "").lower()
    specified = value is not None and not (isinstance(value, str) and not value.strip())
    if specified:
        return {"status": "specified", "value": value, "label": value}
    if action in {"enter", "enter_now", "accumulate"}:
        return {"status": "unspecified", "value": None, "label": "Unspecified"}
    if action in {"watch", "hold_off"}:
        return {"status": "not_applicable", "value": None, "label": "0% — wait for an actionable call"}
    return {"status": "unspecified", "value": None, "label": "Unspecified"}


def build_metadata(ticker, state, history, benchmark, *, ticker_download=None, benchmark_download=None,
                   clock=HOSTED_CLOCK, evidence="worker_observation"):
    import data_trust
    ticker_download = ticker_download or {}
    benchmark_download = benchmark_download or {}
    historical = evidence == "historical_reconstruction"
    provider = "supplied_historical_bars" if historical else "yahoo"
    stock = series_provenance(ticker, history, provider=provider, **ticker_download)
    bench = series_provenance("SPY", benchmark, provider=provider, **benchmark_download)
    freshness = [stock["freshness"], bench["freshness"]]
    age = "stale" if "stale" in freshness else "fresh" if all(x == "fresh" for x in freshness) else "unknown"
    assessment = data_trust.assess_decision_data(
        state, price_age_kind=age,
        market_source="historical" if historical else "live",
        benchmark_source="historical" if historical else "live",
    )
    reasons = list(assessment["blocked_reasons"])
    if assessment["status"] == "blocked":
        status = "blocked"
    elif historical:
        status = "unknown"
        reasons.append("Historical reconstruction is not a recorded live decision.")
    elif assessment["status"] != "trusted":
        status = "unknown"
        reasons.extend(assessment["degraded_reasons"])
    elif age != "fresh" or any(x["bar_state"] == "unknown" for x in (stock, bench)):
        status = "unknown"
        reasons.append("Source session or download time could not be verified.")
    else:
        status = "trusted"
    return {
        "version": VERSION,
        "relative_strength": "positional",
        "clock": clock,
        "evidence": evidence,
        "trust": {"status": status, "reasons": reasons, "assessment": assessment},
        "advisory_size": advisory_size(state.get("action"), state.get("entry_size")),
        "provenance": {
            "ticker": stock,
            "benchmark": bench,
            "same_session": (
                stock["session"] == bench["session"]
                if stock["session"] is not None and bench["session"] is not None else None
            ),
        },
    }


_SERIES_FIELDS = (
    "symbol", "provider", "interval", "calendar", "bar_timestamp", "session",
    "session_open", "session_close", "download_started_at", "downloaded_at",
    "bar_state", "freshness", "bar_count",
)


def _public_provenance(provenance):
    if not isinstance(provenance, Mapping):
        return None
    result = {}
    for key in ("ticker", "benchmark"):
        series = provenance.get(key)
        if not isinstance(series, Mapping):
            result[key] = None
            continue
        result[key] = {
            field: series.get(field)
            for field in _SERIES_FIELDS
            if field in series and (series.get(field) is None or isinstance(series.get(field), (str, int)))
        }
    same = provenance.get("same_session")
    result["same_session"] = same if isinstance(same, bool) else None
    if isinstance(provenance.get("research_cutoff"), str):
        result["research_cutoff"] = provenance["research_cutoff"]
    return result


def public_view(receipt, *, now=None):
    """Derive a presentation without rewriting the saved receipt."""
    receipt = receipt if isinstance(receipt, Mapping) else {}
    legacy = receipt.get("data_trust")
    legacy = legacy if isinstance(legacy, Mapping) else {}
    stored = receipt.get("analyze_contract")
    stored = stored if isinstance(stored, Mapping) else {}
    recognized = stored.get("version") == VERSION
    status = "unknown"
    reasons = []
    provenance = None

    if recognized:
        trust = stored.get("trust")
        trust = trust if isinstance(trust, Mapping) else {}
        if trust.get("status") in {"trusted", "blocked", "unknown"}:
            status = trust["status"]
        raw_reasons = trust.get("reasons")
        if isinstance(raw_reasons, list):
            reasons = [str(x) for x in raw_reasons if isinstance(x, str)]
        provenance = _public_provenance(stored.get("provenance"))
    elif legacy.get("status") == "trusted" and legacy.get("executable") is True:
        status = "trusted"

    if legacy.get("executable") is False or legacy.get("status") == "blocked":
        status = "blocked"
        blocked = legacy.get("blocked_reasons")
        if isinstance(blocked, list):
            reasons.extend(str(x) for x in blocked if isinstance(x, str))

    if status == "trusted":
        if legacy.get("freshness") in {"stale", "expired", "blocked"}:
            status = "blocked"
            reasons.append("Market price is stale or unavailable.")
        elif recognized:
            current = utc(now)
            states = []
            unfinished_closed = False
            for key in ("ticker", "benchmark"):
                series = (provenance or {}).get(key) or {}
                symbol = receipt.get("ticker") if key == "ticker" else "SPY"
                states.append(session_freshness(symbol, series.get("session"), current))
                try:
                    bounds = _bounds(_market(symbol), str(series.get("session"))) if series.get("session") else None
                except (TypeError, ValueError):
                    bounds = None
                if series.get("bar_state") == "unfinished" and bounds and current >= bounds[1]:
                    unfinished_closed = True
            if "stale" in states:
                status = "blocked"
                reasons.append("The saved decision uses market data from an earlier session.")
            elif any(x != "fresh" for x in states):
                status = "unknown"
                reasons.append("Current freshness of the saved decision could not be verified.")
            elif unfinished_closed:
                status = "unknown"
                reasons.append("This decision used an unfinished daily bar; a post-close refresh is required to verify the completed session.")
        if recognized and stored.get("evidence") != "worker_observation":
            status = "unknown"
            reasons.append("Historical reconstruction is not a recorded live decision.")

    if status == "unknown" and not reasons:
        reasons.append("This saved decision does not contain a verified data-trust assessment.")

    action = receipt.get("action")
    label = {
        "enter": "Enter", "enter_now": "Enter", "accumulate": "Accumulate",
        "watch": "Watch", "hold_off": "Hold Off", "avoid": "Avoid",
    }.get(str(action or "").lower(), str(action or "unavailable").replace("_", " "))
    if status == "trusted":
        message = f"Data trust: trusted. Saved recommendation: {label}."
        presentation = "verified"
    elif status == "blocked":
        message = f"Data trust: blocked. Saved recommendation: {label}. This recommendation is informational."
        presentation = "informational"
    else:
        message = f"Data trust: unknown. Saved recommendation: {label}. This recommendation is informational and has not been verified as executable."
        presentation = "informational"

    notices = [message]
    if provenance:
        for key, name in (("ticker", str(receipt.get("ticker") or "Ticker")), ("benchmark", "SPY")):
            series = provenance.get(key) or {}
            if series.get("bar_state") == "unfinished":
                notices.append(f"{name} daily bar for {series.get('session')} was unfinished when this decision was generated.")
    elif not recognized:
        notices.append("Source bar completion was not recorded for this saved decision.")

    return {
        "version": VERSION,
        "recorded_version": stored.get("version") if recognized else None,
        "relative_strength": "positional" if recognized else None,
        "clock": stored.get("clock") if recognized and stored.get("clock") in {HOSTED_CLOCK, RESEARCH_CLOCK} else None,
        "evidence": stored.get("evidence") if recognized and stored.get("evidence") in {"worker_observation", "historical_reconstruction"} else "legacy",
        "trust": {
            "status": status,
            "verified_executable": True if status == "trusted" else False if status == "blocked" else None,
            "presentation": presentation,
            "original_action": copy.deepcopy(action),
            "reasons": list(dict.fromkeys(reasons)),
            "message": message,
        },
        "advisory_size": advisory_size(action, receipt.get("entry_size")),
        "provenance": provenance,
        "notices": notices,
    }
