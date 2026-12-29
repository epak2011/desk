"""Google Script buildEmailHTML port; only data adapters and delivery links differ.

Source: outputs/market_scanner_v12_3_clean_email.gs, buildEmailHTML.
Preserve its detailed sections and compact crypto pills, with a decision-first
hierarchy and Trading Desk's visual tokens and wordmark.
"""
from datetime import datetime
from html import escape
from html.parser import HTMLParser
import math
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
from email_brand import inline_brand, crypto_surface

ET = ZoneInfo('America/New_York')


def e(value):
    return escape(str('' if value is None else value), quote=True)


def number(value, decimals=1, suffix=''):
    return f'{value:,.{decimals}f}{suffix}' if isinstance(value, (int, float)) and math.isfinite(value) else 'Unavailable'


def safe_url(value):
    value = str(value or '')
    parsed = urlparse(value)
    return value if parsed.scheme == 'https' and parsed.netloc and not any(c.isspace() for c in value) else ''


def color(status):
    status = str(status or '').lower()
    if status in ('clear', 'retreating', 'expansion', 'favorable', 'enter', 'bull', 'yes', 'aligned'):
        return '#096E4F', '#DCFBDA', '#B5D4CA'
    if status in ('warning', 'firing', 'contraction', 'unfavorable', 'avoid', 'bear', 'no', 'defensive'):
        return '#B52F40', '#FFF1EC', '#F6C8CC'
    return '#7A4400', '#FEF8D8', '#F1D4A1'


def badge(label, status):
    col, bg, border = color(status)
    return f'<span style="display:inline-block;padding:2px 9px;border-radius:4px;font-size:11px;font-weight:700;background:{bg};color:{col};border:1px solid {border};">{e(label)}</span>'


def card(label, content, dark=False):
    style = ' style="background:#031A6B;"' if dark else ''
    label_style = ' style="color:#AACBFF;"' if dark else ''
    return f'<div class="card"{style}><div class="card-pad"><div class="lbl"{label_style}>{e(label)}</div>{content}</div></div>'


def paragraph(text, style=''):
    return f'<div style="font-size:13px;color:#031A6B;line-height:1.7;{style}">{e(text)}</div>'


def lines(items):
    return ''.join(f'<div style="padding:5px 0;font-size:12px;line-height:1.6;">{e(item)}</div>' for item in items if item)


def source_date(value, monthly=False):
    """Observation period, never the download date or an invented release date."""
    try:
        stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return stamp.strftime('%b %Y' if monthly else '%b %d, %Y')
    except (ValueError, TypeError):
        return 'Date unavailable'


def observation_dates(assets, macro):
    rows = [(symbol.replace('^VIX', 'VIX'), source_date((assets.get(symbol) or {}).get('observed_at')))
            for symbol in ('SPY', '^VIX')]
    lineage = macro.get('observations') or {}
    for key, label, monthly in [('ism','ISM · observation month',True),
                                ('unemployment','Unemployment · observation month',True),
                                ('hy_oas_bps','High-yield spreads',False),
                                ('yield_curve_bps','Yield curve',False),
                                ('fear_greed','Crypto Fear & Greed',False)]:
        if macro.get(key) is not None:
            rows.append((label, source_date((lineage.get(key) or {}).get('observed_at'), monthly)))
    return '<table role="presentation" width="100%" style="border-collapse:collapse;">' + ''.join(
        f'<tr><td style="font-size:11px;color:#586A86;padding:3px 0;">{e(label)}</td><td align="right" style="font-size:11px;color:#031A6B;padding:3px 0;">{e(date)}</td></tr>'
        for label, date in rows) + '</table>'


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts = []; self.skip = False
    def handle_starttag(self, tag, attrs):
        if tag in ('style', 'head'): self.skip = True
        if tag in ('div', 'tr', 'br', 'p'): self.parts.append('\n')
        if tag == 'td': self.parts.append(' | ')
        if tag == 'a' and not self.skip:
            url = dict(attrs).get('href')
            if url: self.parts.append(f' {url} ')
    def handle_endtag(self, tag):
        if tag in ('style', 'head'): self.skip = False
        if tag in ('div', 'tr', 'p'): self.parts.append('\n')
    def handle_data(self, data):
        if not self.skip: self.parts.append(data)


def render(snapshot, *, app_url, unsubscribe_url):
    assets, macro = snapshot.get('assets') or {}, snapshot.get('macro') or {}
    signals, crypto = snapshot.get('signals') or {}, snapshot.get('crypto_regime') or {}
    # Rich fields are read from the saved contract, never generated during rendering.
    context = snapshot.get('daily_context') or {}
    editorial = snapshot.get('briefing_editorial') or {}
    if not context and editorial: context = editorial.get('daily_context') or editorial
    stance = snapshot.get('opportunity_label') or snapshot.get('portfolio_stance') or 'Unavailable'
    action = str(snapshot.get('opportunity_action') or 'Unavailable').replace('_', ' ').upper()
    timing = snapshot.get('entry_timing') or 'Unavailable'
    ism = macro.get('ism')
    regime = ('Expansion' if ism >= 50 else 'Contraction') if isinstance(ism, (int, float)) else 'Unavailable'
    stamp = datetime.fromisoformat(str(snapshot['generated_at']).replace('Z', '+00:00')).astimezone(ET)
    date_str = stamp.strftime('%a, %b %d %Y')
    explanation = snapshot.get('why_today_fallback') or snapshot.get('why_today') or 'Current market context unavailable.'
    outlook = {'hold_off': 'Be selective', 'enter': 'Enter selectively', 'enter_now': 'Enter selectively',
               'avoid': 'Avoid new exposure', 'wait': 'Wait', 'watch': 'Watch for now', 'accumulate': 'Accumulate gradually'}.get(
                   str(snapshot.get('opportunity_action') or '').lower(), 'Unavailable')
    timing_display = 'Wait for a pullback' if str(timing).lower() == 'pullback watch' else str(timing)
    change_display = {'unchanged': 'No change', 'improved': 'Improved', 'deteriorated': 'Deteriorated'}.get(
        str(snapshot.get('change_label') or '').lower(), snapshot.get('change_label') or 'Comparison unavailable')
    # Same published economic signals the Market Outlook page shows; crypto stays in its own card.
    manufacturing = {'CLEAR': 'Manufacturing expansion', 'WARNING': 'Manufacturing contraction'}
    employment = {'CLEAR': 'No unemployment trigger', 'APPROACHING': 'Unemployment pressure building',
                  'FIRING': 'Unemployment trigger active', 'RETREATING': 'Unemployment pressure easing'}
    backdrop = ' · '.join(filter(None, (manufacturing.get(str(signals.get('t1_ism') or '').upper()),
                                         employment.get(str(signals.get('t2_unemployment') or '').upper())))) or 'Unavailable'
    cells = [('Longer-term outlook · 2–12 weeks', outlook), ('Near-term timing · days–2 weeks', timing_display),
             ('Since the last update', change_display), ('Background context · economic backdrop', backdrop)]
    grid = '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="border-collapse:collapse;margin-bottom:12px;">'
    for index in (0, 2):
        grid += '<tr>'
        for column, (label, value) in enumerate(cells[index:index+2]):
            col = '#266EFF' if label == 'Short-Term' else color(value)[0]
            border = ('border-right:1px solid #D5E0ED;' if column == 0 else '') + ('border-top:1px solid #D5E0ED;' if index else '')
            grid += f'<td style="padding:10px 12px;width:50%;vertical-align:top;{border}"><div style="font-size:8px;font-weight:800;letter-spacing:1.5px;text-transform:uppercase;color:#586A86;margin-bottom:3px;">{label}</div><div style="font-size:17px;font-weight:800;color:{col};line-height:1.1;">{e(value)}</div></td>'
        grid += '</tr>'
    grid += '</table>'
    decision = f'<div style="font-size:23px;font-weight:800;color:#fff;line-height:1.3;">{e(action)}</div><div style="font-size:13px;color:#BCCEF6;margin-top:5px;">{e(stance)} · Near-term timing: {e(timing)}</div>'
    decision += paragraph(explanation, 'color:#fff;margin-top:12px;')
    decision += '<div style="border-top:1px solid #395296;margin-top:14px;padding-top:12px;"><div style="font-size:9px;color:#AACBFF;text-transform:uppercase;letter-spacing:1px;font-weight:700;">Since the last update</div>'
    decision += paragraph(snapshot.get('change_detail') or 'Change comparison unavailable.', 'color:#fff;margin-top:4px;') + '</div>'
    body = card('Delivery update',paragraph(snapshot['delivery_notice'])) if snapshot.get('delivery_notice') else ''
    body += card('The Call', decision, dark=True)
    body += card('Market Briefing' if snapshot.get('delivery_notice') else 'Morning Briefing', grid)
    spy, vix = assets.get('SPY') or {}, assets.get('^VIX') or {}
    # The app supplies SPY, not the SPX cash index: preserve the real instrument label.
    change = spy.get('change_pct')
    move_color = '#096E4F' if isinstance(change, (int, float)) and change >= 0 else '#B52F40'
    market = f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="border-collapse:collapse;"><tr><td style="width:50%;padding:0 8px 6px 0;font-size:13px;color:#666;"><strong style="font-size:16px;color:#031A6B;">SPY {number(spy.get("last"), 2)}</strong> <span style="color:{move_color}">{number(change, 1, "%")}</span></td><td style="width:50%;padding:0 0 6px 8px;font-size:13px;color:#666;">VIX <strong>{number(vix.get("last"))}</strong> &nbsp;F&amp;G <strong>{number(macro.get("fear_greed"), 0)} {e(macro.get("fear_greed_label"))}</strong></td></tr></table>'
    metric = crypto.get('metrics') or {}
    if metric:
        market += paragraph(f'BTC ${number(metric.get("btc_price"), 0)} ({number(metric.get("vs_200d_pct"), 1, "%")} vs 200d) · ETH ${number(metric.get("eth_price"), 0)}')
    headline = context.get('dc_summary') or context.get('headline') or explanation
    market += paragraph('SPY observation: ' + source_date(spy.get('observed_at')) + ' · VIX observation: ' + source_date(vix.get('observed_at')), 'font-size:10px;color:#586A86;')
    market += '<div style="border-top:1px solid #D5E0ED;margin-top:12px;padding-top:12px;"><div class="lbl">Today\'s Context</div>' + paragraph(headline) + '</div>'
    forward = editorial.get('forward_watch') or snapshot.get('forward_watch') or []
    watch_rows = []
    for item in forward[:5]:
        if isinstance(item, dict):
            title, text = item.get('title') or item.get('bullet') or '', item.get('body') or ''
        else: title, text = str(item), ''
        watch_rows.append(f'<div style="padding:7px 0;border-bottom:1px solid #F3F6FA;font-size:12px;line-height:1.55;"><strong>{e(title)}</strong> <span style="color:#586A86;">→</span> <span style="color:#555;">{e(text)}</span></div>')
    market += '<div style="border-top:1px solid #D5E0ED;margin-top:12px;padding-top:12px;"><div class="lbl">Forward Watch · next 1–7 days</div>' + (''.join(watch_rows) or paragraph('No verified forward watch available.')) + '</div>'
    body += card("Today's Market", market)
    stories = context.get('dc_stories') or context.get('stories') or []
    has_research = bool(stories)
    if not stories:
        stories = [dict(headline=item.get('title'), what_happened=item.get('summary') or item.get('description'), category=item.get('category'), source=item.get('source'), url=item.get('url'), published_at=item.get('published_at'), evidence_type='feed') for item in snapshot.get('news') or []]
    intelligence = [] if has_research else [paragraph('Detailed research is unavailable for this briefing. The headlines below are source-feed summaries; they do not change the engine’s decision.', 'font-size:11px;color:#586A86;')]
    additional = []
    for index, story in enumerate(stories[:7], 1):
        if not story.get('headline'): continue
        content = f'<div style="font-size:9px;color:#586A86;font-weight:800;text-transform:uppercase;letter-spacing:1px;">{e(story.get("category") or "Market News")} · {index}</div><div style="font-size:15px;color:#031A6B;font-weight:800;line-height:1.4;margin:5px 0;">{e(story["headline"])}</div>'
        content += paragraph(story.get('what_happened') or 'Article details unavailable for this saved snapshot.')
        for key, label in [('what_changed','What changed'),('tone','Tone / forward guidance'),('market_reaction','Market reaction'),('why_it_matters','Why it matters'),('watch','What to monitor')]:
            if story.get(key): content += f'<div style="font-size:12px;color:#333;line-height:1.65;margin-top:5px;"><strong>{label}:</strong> {e(story[key])}</div>'
        url = safe_url(story.get('url'))
        if url: content += f'<div style="font-size:11px;margin-top:6px;"><a href="{e(url)}" style="color:#266EFF;">Source: {e(story.get("source") or "Read article")}</a> · {e(source_date(story.get("published_at")))}</div>'
        target = intelligence if index <= 3 else additional
        target.append(f'<div style="padding:14px 0;border-bottom:1px solid #D5E0ED;">{content}</div>')
    if additional:
        intelligence.append('<div class="lbl" style="margin-top:18px;">More market developments</div>' + ''.join(additional))
    calendar = snapshot.get('economic_calendar') or []
    calendar_html = ''
    for item in calendar[:5]:
        try: event_time = datetime.fromisoformat(item['starts_at']).astimezone(ET).strftime('%a, %b %d · %I:%M %p %Z')
        except (KeyError, ValueError, TypeError): continue
        calendar_html += f'<div style="font-size:12px;line-height:1.6;padding:5px 0;border-bottom:1px solid #D5E0ED;"><strong>{e(event_time)} · {e(item.get("event"))}</strong> — {e(item.get("why_it_matters"))}</div>'
    if calendar_html:
        intelligence.append('<div style="font-size:10px;font-weight:800;color:#586A86;text-transform:uppercase;letter-spacing:1px;margin-top:15px;">Upcoming Economic &amp; Market Calendar</div>' + calendar_html)
    coverage = snapshot.get('calendar_coverage') or {}
    unavailable = [name for name, value in coverage.items() if value != 'verified']
    if unavailable: intelligence.append(paragraph('Calendar is partial: some scheduled releases may be missing. Check official calendars before acting.', 'font-size:11px;color:#586A86;'))
    body += card("Market Intelligence · Today's Key Developments", ''.join(intelligence) or paragraph('Verified news details unavailable. No stories or source links are invented.'))
    triggers = context.get('dc_watch_triggers') or context.get('watch_triggers') or snapshot.get('watch_triggers') or []
    body += card('Market Scenarios & Signals', lines(triggers) or paragraph('No additional scenario triggers available.'))
    call = f'<div style="font-size:12px;color:#031A6B;margin-bottom:10px;">{e(regime)} manufacturing backdrop · Score {e(snapshot.get("score"))}</div><table role="presentation" width="100%"><tr>'
    for label, key in [('T1','t1_ism'),('T2','t2_unemployment'),('T3','t3_hy_oas')]:
        value = signals.get(key) or 'UNKNOWN'; call += f'<td style="width:33%;">{badge(label + " " + value, value)}</td>'
    body += card('Framework gauges · published readings', call + '</tr></table>')
    if crypto:
        phase = (crypto.get('cycle') or {}).get('label') or 'Unavailable'
        content = f'<div style="margin-bottom:10px;font-size:13px;"><strong style="font-size:16px;">BTC ${number(metric.get("btc_price"), 0)}</strong> · {number(metric.get("vs_200d_pct"), 1, "%")} vs 200d &nbsp; ETH ${number(metric.get("eth_price"), 0)}<br>{e(phase.upper())}</div>'
        content += '<table role="presentation" cellpadding="0" cellspacing="5" width="100%" style="table-layout:fixed;"><tr>'
        for label, key in [('Bull or bear?','trend'),('Good time to add?','opportunity'),('BTC or alts?','positioning')]:
            item = crypto.get(key) or {}; value = item.get('label') or 'Unavailable'; bg,bor = crypto_surface(item.get('tone')); col = '#031A6B'
            content += f'<td style="background:{bg};border:1px solid {bor};border-radius:4px;padding:5px 6px;text-align:center;"><div style="font-size:10px;color:#586A86;font-weight:600;">{label}</div><div style="font-size:14px;color:{col};font-weight:800;">{e(value)}</div></td>'
        content += '</tr></table><div style="font-size:10px;color:#586A86;margin-top:6px;">Alignment: <strong style="color:#031A6B;">' + e(crypto.get('alignment')) + '</strong></div>'
        conviction = next((item.get('body') for item in crypto.get('narrative') or [] if item.get('heading') == 'Conviction'), '')
        if conviction: content += paragraph(conviction, 'font-size:13px;font-style:normal;border-top:1px solid #F3F6FA;padding-top:8px;margin-top:8px;')
        if metric.get('btc_dominance_is_estimate'): content += paragraph('Positioning uses estimated dominance; live dominance confirmation unavailable.', 'font-size:10px;color:#586A86;')
        body += card('Crypto', content)
    dates = paragraph('Dates below identify the underlying observations. Monthly figures describe their observation month, not today’s release.', 'font-size:11px;color:#586A86;margin-bottom:8px;')
    if snapshot.get('snapshot_id'):
        dates += paragraph(f"Snapshot {snapshot['snapshot_id']} · Captured {stamp.strftime('%I:%M %p %Z')}", 'font-size:11px;color:#586A86;margin-bottom:8px;')
    body += card('Source dates and freshness', dates + observation_dates(assets, macro))
    alerts = [f'{label} FIRING' for label,key in [('T1','t1_ism'),('T2','t2_unemployment'),('T3','t3_hy_oas')] if signals.get(key) == 'FIRING']
    alert_bar = f'<div style="background:#B52F40;padding:10px 20px;text-align:center;font-size:13px;font-weight:700;color:#fff;">ALERT: {e(" · ".join(alerts))}</div>' if alerts else ''
    css = 'body{margin:0;padding:0;background:#F3F6FA;font-family:"Inter Tight","Segoe UI",Helvetica,Arial,sans-serif;}.wrap{max-width:600px;margin:0 auto;background:#F3F6FA;}.card{background:#fff;border:1px solid #D5E0ED;border-radius:10px;margin:10px 16px;overflow:hidden;}.card-pad{padding:16px 20px;}.lbl{font-size:9px;font-weight:800;letter-spacing:2px;text-transform:uppercase;color:#586A86;margin-bottom:10px;}@media(max-width:480px){.card{margin:8px 10px;}.card-pad{padding:14px 16px;}}'
    header = f'<div style="background:#fff;padding:24px 20px 18px;border-bottom:3px solid #266EFF;"><a href="{e(app_url)}/market" style="text-decoration:none;"><img src="{e(app_url)}/trading-desk-email-logo.png" width="210" height="46" alt="Trading Desk" style="display:block;max-width:100%;height:auto;border:0;"></a><div style="font-size:21px;font-weight:800;color:#031A6B;line-height:1.25;margin-top:18px;">Market Decision Brief</div><div style="font-size:12px;color:#586A86;margin-top:6px;">{e(date_str)}</div></div>'

    footer = f'<div style="text-align:center;padding:20px 16px 28px;"><a href="{e(app_url)}/market" style="display:inline-block;background:#031A6B;color:#fff;text-decoration:none;font-size:13px;font-weight:700;padding:12px 28px;border-radius:8px;">Open Market Outlook →</a><div style="margin-top:12px;font-size:11px;color:#586A86;">Trading Desk · Market context, not an individual stock recommendation.<br>Alternative.me Fear &amp; Greed is a crypto risk-appetite proxy, not an equity sentiment index.<br><a href="{e(unsubscribe_url)}">Unsubscribe</a></div></div>'
    html = f'<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"><title>Market Decision Brief</title><style>{css}</style></head><body><div class="wrap">{header}{alert_bar}{body}{footer}</div></body></html>'
    html = inline_brand(html)
    plain = PlainText(); plain.feed(html)
    text = '\n'.join(' '.join(line.split()).strip(' |') for line in ''.join(plain.parts).splitlines() if line.strip(' |'))
    return {'html': html, 'text': text}
