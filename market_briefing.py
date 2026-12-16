"""Market Outlook email: presentation of the saved app contract, never new rules."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from html import escape
import math
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

ET = ZoneInfo('America/New_York')
VERSION = 'market-briefing-v1'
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
    return local.weekday() < 5 and (9, 15) <= (local.hour, local.minute) < (10, 30)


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
        raise ValueError('Market briefing withheld: required source observations are missing or stale.')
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
    base = _safe_url(app_url).rstrip('/')
    unsub = _safe_url(unsubscribe_url)
    if not base or not unsub:
        raise ValueError('HTTPS app and unsubscribe URLs are required.')
    e = lambda value: escape(str(value or ''), quote=True)
    macro, assets = snapshot.get('macro') or {}, snapshot.get('assets') or {}
    stance = snapshot.get('opportunity_label') or snapshot.get('portfolio_stance') or 'Unavailable'
    action = snapshot.get('opportunity_action') or 'Unavailable'
    parts = []
    plain = []

    def section(title, content, text):
        parts.append(f'<h2 style="font-size:17px;margin:28px 0 12px;color:#101e5a">{e(title)}</h2>{content}')
        plain.extend([title, text, ''])

    summary = [('Opportunity · 2–12 weeks', stance), ('Action', str(action).replace("_", " ").upper()),
               ('Execution · days–2 weeks', snapshot.get('entry_timing')), ('Change', snapshot.get('change_label'))]
    section('The market call', '<table width="100%" cellpadding="10" style="border-collapse:collapse;background:#f5f7fc">' + ''.join(
        f'<tr><td style="color:#596a85">{e(label)}</td><td style="font-weight:700;text-align:right">{e(value)}</td></tr>' for label, value in summary) + '</table>',
        '\n'.join(f'{label}: {value}' for label, value in summary))
    # Deterministic explanation avoids introducing new AI claims during delivery.
    explanation = snapshot.get('why_today_fallback') or snapshot.get('why_today') or 'Context unavailable for this snapshot.'
    section('Why this call', f'<p>{e(explanation)}</p>', explanation)
    market_rows = []
    for symbol, label in (('SPY', 'S&P 500 ETF · SPY'), ('QQQ', 'Nasdaq 100 ETF · QQQ'), ('RSP', 'Equal-weight S&P 500 · RSP'), ('HYG', 'High-yield credit · HYG'), ('^VIX', 'VIX')):
        item = assets.get(symbol) or {}
        market_rows.append((label, _number(item.get('last'), decimals=2), _number(item.get('change_pct'), '%'), str(item.get('observed_at') or '')[:10]))
    section('Market snapshot', '<table width="100%" cellpadding="9" style="border-collapse:collapse;font-size:13px"><tr style="color:#596a85"><th align="left">Market</th><th>Level</th><th>Day</th><th>Observation</th></tr>' + ''.join(
        f'<tr style="border-top:1px solid #e3e8f1"><td>{e(label)}</td><td align="right">{e(value)}</td><td align="right">{e(change)}</td><td align="right">{e(day)}</td></tr>' for label, value, change, day in market_rows) + '</table>',
        '\n'.join(' | '.join(row) for row in market_rows))
    signals = snapshot.get('signals') or {}
    macro_rows = [('ISM manufacturing PMI', _number(macro.get('ism')), signals.get('t1_ism'), 'ism'),
                  ('Unemployment', _number(macro.get('unemployment'), '%'), signals.get('t2_unemployment'), 'unemployment'),
                  ('High-yield spread', _number(macro.get('hy_oas_bps'), ' bps', 0), signals.get('t3_hy_oas'), 'hy_oas_bps'),
                  ('10Y–2Y Treasury spread', _number(macro.get('yield_curve_bps'), ' bps', 0), signals.get('yield_curve'), 'yield_curve_bps')]
    section('Macro context', '<table width="100%" cellpadding="9" style="border-collapse:collapse;font-size:13px">' + ''.join(
        f'<tr style="border-bottom:1px solid #e3e8f1"><td>{e(label)}<br><small style="color:#596a85">{e(((macro.get("observations") or {}).get(key) or {}).get("observed_at"))}</small></td><td align="right">{e(value)}</td><td align="right">{e(signal)}</td></tr>' for label, value, signal, key in macro_rows) + '</table><p style="font-size:12px;color:#596a85">Macro context does not prescribe an allocation. Scores use the current Trading Desk engine.</p>',
        '\n'.join(f'{label}: {value} · {signal}' for label, value, signal, _ in macro_rows))
    fg = f'{_number(macro.get("fear_greed"), decimals=0)} · {macro.get("fear_greed_label") or "Unavailable"}'
    section('Sentiment', f'<p>{e(fg)}</p><p style="font-size:12px;color:#596a85">Alternative.me crypto Fear &amp; Greed is a risk-appetite proxy, not an equity sentiment index.</p>', fg + ' (Alternative.me crypto sentiment proxy)')
    for title, key in [('Supporting signals', 'drivers'), ('Risks', 'risks'), ('Watch triggers', 'watch_triggers')]:
        items = snapshot.get(key) or []
        if items:
            section(title, '<ul>' + ''.join(f'<li style="margin-bottom:8px">{e(item)}</li>' for item in items) + '</ul>', '\n'.join(str(item) for item in items))
    watch = snapshot.get('forward_watch') or []
    if watch:
        section('Forward watch', ''.join(f'<p><strong>{e(item.get("title"))}</strong><br>{e(item.get("body"))}</p>' for item in watch if isinstance(item, dict)),
                '\n'.join(f'{item.get("title")}: {item.get("body")}' for item in watch if isinstance(item, dict)))
    news = [item for item in snapshot.get('news') or [] if isinstance(item, dict) and item.get('title')][:5]
    if news:
        section('Market developments', ''.join(f'<p><strong>{e(item.get("title"))}</strong><br>{e(item.get("summary") or item.get("description"))}' +
                (f'<br><a href="{e(_safe_url(item.get("url") or item.get("link")))}">Read source</a>' if _safe_url(item.get('url') or item.get('link')) else '') + '</p>' for item in news),
                '\n'.join(str(item.get('title')) for item in news))
    crypto = snapshot.get('crypto_regime') or {}
    if crypto:
        text = f'{(crypto.get("cycle") or {}).get("label", "Unavailable")} · {(crypto.get("trend") or {}).get("label", "Unavailable")}'
        section('Crypto context', f'<p>{e(text)}</p><p>{e((crypto.get("cycle") or {}).get("detail"))}</p>', text)
    stamp = timestamp(snapshot.get('generated_at'))
    stamp_label = stamp.astimezone(ET).strftime('%b %d, %Y · %I:%M %p %Z') if stamp else 'Unknown'
    body = ''.join(parts)
    html = f'''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head><body style="margin:0;background:#f4f6fa;color:#17264a;font:15px/1.6 Arial,sans-serif"><table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:24px 12px"><table role="presentation" width="640" style="width:100%;max-width:640px;background:white;border:1px solid #e3e8f1;border-radius:12px"><tr><td style="padding:28px"><div style="font-size:12px;letter-spacing:2px;color:#596a85">TRADING DESK</div><h1 style="font-size:27px;line-height:1.25;margin:8px 0">Market Outlook</h1><p style="color:#596a85;font-size:13px">Morning briefing · {e(stamp_label)}</p>{body}<p style="margin-top:30px"><a href="{e(base)}/market" style="display:inline-block;background:#233ee5;color:white;padding:11px 18px;text-decoration:none;border-radius:6px">Open Market Outlook →</a></p><p style="font-size:12px;color:#596a85">Same saved snapshot as the app · Engine {e(snapshot.get('engine_version'))}<br>Market context, not an individual stock recommendation.<br><a href="{e(unsub)}">Unsubscribe</a></p></td></tr></table></td></tr></table></body></html>'''
    subject = f'Trading Desk · Market Outlook · {snapshot.get("day")} | {str(action).replace("_", " ").upper()} | {stance}'
    return {'subject': subject, 'html': html, 'text': '\n'.join(['Trading Desk · Market Outlook', stamp_label, ''] + plain + [base + '/market', 'Unsubscribe: ' + unsub]), 'version': VERSION}
