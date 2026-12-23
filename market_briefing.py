"""Market Outlook email: presentation of the saved app contract, never new rules."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from html import escape
import math
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

ET = ZoneInfo('America/New_York')
VERSION = 'trading-desk-brand-aligned-v3'
CORE_ASSETS = ('SPY', 'QQQ', 'RSP', 'HYG', '^VIX')
MACRO_LIMITS = {'ism': 75, 'unemployment': 75, 'hy_oas_bps': 10, 'yield_curve_bps': 10}


def timestamp(value):
    try:
        result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return result if result.tzinfo else result.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def briefing_due(now=None):
    local = (now or datetime.now(timezone.utc)).astimezone(ET)
    # Bounded morning window: delayed runners must not send a morning call at night.
    return local.weekday() < 5 and (9, 20) <= (local.hour, local.minute) < (10, 30)


def catchup_due(now=None):
    """Explicit operator recovery only; never an automatic afternoon schedule."""
    local = (now or datetime.now(timezone.utc)).astimezone(ET)
    return local.weekday() < 5 and (9,20) <= (local.hour,local.minute) < (16,30)


def latest_completed_session(now):
    import exchange_calendars as calendars
    local = now.astimezone(ET)
    day = local.date()
    calendar = calendars.get_calendar('XNYS')
    if (local.hour, local.minute) < (16, 0):
        day -= timedelta(days=1)
    return calendar.date_to_session(day.isoformat(), direction='previous').date()


def audit_snapshot(snapshot, now=None):
    """Audit observations, independently of when a worker happened to run."""
    current = now or datetime.now(timezone.utc)
    day = current.astimezone(ET).date()
    expected = latest_completed_session(current)
    import exchange_calendars as calendars
    local = current.astimezone(ET)
    if calendars.get_calendar('XNYS').is_session(day.isoformat()) and (local.hour, local.minute) >= (10, 0):
        expected = day
    issues, rows = [], []
    for symbol in CORE_ASSETS:
        item = (snapshot.get('assets') or {}).get(symbol) or {}
        observed = timestamp(item.get('observed_at'))
        valid = observed is not None and expected <= observed.date() <= day
        value = item.get('last')
        valid = valid and isinstance(value, (int, float)) and math.isfinite(value) and value > 0
        rows.append({'input': symbol, 'observed_at': item.get('observed_at'), 'current': bool(valid), 'required': True})
        if not valid:
            issues.append(f'{symbol}: missing or older than last completed U.S. session')
    macro = snapshot.get('macro') or {}
    lineage = macro.get('observations') or {}
    for key, max_age in MACRO_LIMITS.items():
        item = lineage.get(key) or {}
        stamp = timestamp(item.get('observed_at'))
        value = macro.get(key)
        valid = (stamp is not None and 0 <= (day - stamp.date()).days <= max_age
                 and isinstance(value, (int, float)) and math.isfinite(value))
        rows.append({'input': key, 'observed_at': item.get('observed_at'), 'current': bool(valid), 'required': True})
        if not valid:
            issues.append(f'{key}: missing or stale observation')
    return {'status': 'blocked' if issues else 'trusted', 'executable': not issues, 'issues': issues,
            'observations': rows, 'checked_at': current.isoformat(), 'expected_equity_session': expected.isoformat()}


def validate_for_delivery(snapshot, now=None):
    current = now or datetime.now(timezone.utc)
    generated = timestamp(snapshot.get('generated_at'))
    local_day = current.astimezone(ET).date().isoformat()
    if not generated or not 0 <= (current - generated).total_seconds() <= 1800 or snapshot.get('day') != local_day:
        raise ValueError('Market briefing requires a completed app snapshot from the last 30 minutes and current ET day.')
    audit = audit_snapshot(snapshot, current)
    if not audit['executable']:
        raise ValueError('Market briefing withheld: ' + '; '.join(audit['issues']))
    return audit


def delivery_key(recipient, day):
    # Stable across refreshes, rule versions and reruns: one morning email per recipient/day.
    return 'market-briefing-' + sha256(f'{recipient.strip().lower()}|{day}'.encode()).hexdigest()[:32]


def _safe_url(value):
    parsed = urlparse(str(value or ''))
    return str(value) if parsed.scheme == 'https' and parsed.netloc else ''


def _number(value, suffix='', decimals=1):
    return f'{value:,.{decimals}f}{suffix}' if isinstance(value, (int, float)) and math.isfinite(value) else 'Unavailable'


def render(snapshot, *, app_url, unsubscribe_url):
    """Use the Google Script template with the shared Trading Desk snapshot."""
    import legacy_email_template
    base, unsub = _safe_url(app_url).rstrip('/'), _safe_url(unsubscribe_url)
    if not base or not unsub:
        raise ValueError('HTTPS app and unsubscribe URLs are required.')
    result = legacy_email_template.render(snapshot, app_url=base, unsubscribe_url=unsub)
    action = str(snapshot.get('opportunity_action') or 'Unavailable').replace('_', ' ').upper()
    stance = snapshot.get('opportunity_label') or snapshot.get('portfolio_stance') or 'Unavailable'
    prefix = '[Delayed delivery] ' if snapshot.get('delivery_notice') else ''
    return dict(result, subject=f'{prefix}Trading Desk · Market Outlook · {snapshot.get("day")} | {action} | {stance}', version=VERSION)
