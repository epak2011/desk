"""Public, bounded briefing evidence. No model calls, guessed dates or article scraping."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import re
import ssl
import urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo
import certifi

ET_ZONE = ZoneInfo('America/New_York')
FEEDS = {
    'MarketWatch': 'https://feeds.content.dowjones.io/public/rss/mw_topstories',
    'BBC Business': 'https://feeds.bbci.co.uk/news/business/rss.xml',
    'Federal Reserve': 'https://www.federalreserve.gov/feeds/press_all.xml',
    'NPR Business': 'https://feeds.npr.org/1006/rss.xml',
    'The Guardian': 'https://www.theguardian.com/business/rss',
}
CALENDARS = {'BEA': 'https://www.bea.gov/news/schedule',
             'BLS': 'https://www.bls.gov/schedule/news_release/bls.ics'}
# The HTML schedule covers one calendar year and can be empty in late December.
BEA_ICS = 'https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics'

class Text(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts = []
    def handle_data(self, data):
        self.parts.append(data)

def clean(value):
    parser = Text(); parser.feed(str(value or ''))
    return ' '.join(' '.join(parser.parts).split())

def download(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'TradingDesk/1.0'})
    with urllib.request.urlopen(request, timeout=10, context=ssl.create_default_context(cafile=certifi.where())) as response:
        return response.read(1_000_000).decode('utf-8-sig')

def parse_feed(document, source, now):
    rows = []
    for item in ET.fromstring(document).findall('./channel/item')[:35]:
        if source == 'Federal Reserve' and 'Monetary Policy' not in (item.findtext('category') or ''):
            continue
        try:
            published = parsedate_to_datetime(item.findtext('pubDate') or '').astimezone(timezone.utc)
        except (ValueError, TypeError):
            continue
        if not 0 <= (now - published).total_seconds() <= 3 * 86400:
            continue
        title, url = clean(item.findtext('title')), (item.findtext('link') or '').strip()
        if not title or not url.startswith('https://'):
            continue
        summary = clean(item.findtext('description'))
        # Short attributed feed excerpt, never a reconstructed full article.
        words = summary.split()
        summary = ' '.join(words[:25]) + ('…' if len(words) > 25 else '')
        if summary.casefold().rstrip('.') == title.casefold().rstrip('.'):
            summary = ''
        rows.append(dict(title=title, url=url, source=source, published_at=published.isoformat(),
                         category='economy' if source == 'Federal Reserve' else 'markets',
                         summary=summary, evidence_type='publisher_rss', summary_source=source))
    return rows

class BeaTable(HTMLParser):
    def __init__(self):
        super().__init__(); self.active = False; self.rows = []; self.row = None; self.cell = None
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'table' and attrs.get('id') == 'release-schedule-table': self.active = True
        if not self.active: return
        if tag == 'tr': self.row = []
        if tag in ('th', 'td'): self.cell = []
    def handle_data(self, data):
        if self.active and self.cell is not None: self.cell.append(data)
    def handle_endtag(self, tag):
        if not self.active: return
        if tag in ('th', 'td') and self.cell is not None:
            if self.row is not None: self.row.append(' '.join(' '.join(self.cell).split()))
            self.cell = None
        if tag == 'tr' and self.row:
            self.rows.append(self.row); self.row = None
        if tag == 'table': self.active = False

def event_context(title):
    low = title.lower()
    if 'gdp' in low or 'domestic product' in low:
        return 'Growth and profits help test the earnings backdrop behind equity prices.', 'Separate revisions from new-period information and watch whether credit confirms the growth picture.'
    if any(word in low for word in ('income', 'outlays', 'pce', 'consumer price', 'producer price')):
        return 'Inflation and household demand affect the rates outlook and equity discount rates.', 'Watch inflation and spending alongside Treasury yields; a release alone does not override the market call.'
    if any(word in low for word in ('employment', 'payroll', 'job openings', 'labor')):
        return 'Labor-market releases help distinguish resilient demand from weakening growth.', 'Compare employment and unemployment with the next release; watch credit and breadth for confirmation.'
    return 'This scheduled release adds evidence about the economic backdrop.', 'Compare the release with its prior observation; do not infer an automatic trading instruction.'

def parse_bea(document):
    parser = BeaTable(); parser.feed(document)
    year = next((re.search(r'Year (\d{4})', cell).group(1) for row in parser.rows for cell in row if re.search(r'Year (\d{4})', cell)), None)
    if not year: raise ValueError('BEA release-year header missing')
    rows = []
    for row in parser.rows:
        if len(row) < 3 or row[0].startswith('Year'): continue
        try:
            start = datetime.strptime(row[0] + ' ' + year, '%B %d %I:%M %p %Y').replace(tzinfo=ET_ZONE)
        except ValueError:
            continue  # Unscheduled/TBA events are not assigned invented dates.
        rows.append(dict(event=row[2], starts_at=start.isoformat(), source='BEA', url=CALENDARS['BEA']))
    return rows

def parse_bls(document, source='BLS'):
    if 'BEGIN:VCALENDAR' not in document: raise ValueError(f'{source} calendar unavailable')
    document = re.sub(r'\r?\n[ \t]', '', document)
    rows = []
    for block in document.split('BEGIN:VEVENT')[1:]:
        fields = {}
        for line in block.split('END:VEVENT')[0].splitlines():
            if ':' in line:
                key, value = line.split(':', 1); fields[key] = value
        title = fields.get('SUMMARY', '').replace('\\,', ',').replace('\\n', ' ')
        entry = next(((key, value) for key, value in fields.items() if key.startswith('DTSTART')), None)
        if not title or not entry: continue
        key, value = entry
        try:
            if value.endswith('Z'): start = datetime.strptime(value, '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc)
            elif 'TZID=US-Eastern' in key or 'TZID=America/New_York' in key:
                start = datetime.strptime(value, '%Y%m%dT%H%M%S').replace(tzinfo=ET_ZONE)
            else: continue
        except ValueError: continue
        rows.append(dict(event=title, starts_at=start.isoformat(), source=source, url=CALENDARS[source]))
    return rows

def bea_events(document, now):
    """Prefer the HTML schedule; use BEA's official calendar feed when it runs out."""
    try: rows = parse_bea(document)
    except ValueError: rows = []
    horizon = now + timedelta(days=7)
    starts = [datetime.fromisoformat(row['starts_at']) for row in rows]
    if starts and (max(starts) >= horizon or horizon.year == max(starts).year):
        return rows
    try: feed = parse_bls(download(BEA_ICS), 'BEA')
    except Exception: feed = []
    if any(datetime.fromisoformat(row['starts_at']) >= now for row in feed):
        return feed
    if rows: return rows
    raise ValueError('BEA calendar unavailable')

def collect(now=None):
    now = now or datetime.now(timezone.utc)
    def fetch(item):
        name, url = item
        try: return name, download(url), None
        except Exception: return name, '', 'Source unavailable'
    with ThreadPoolExecutor(max_workers=5) as pool:
        documents = list(pool.map(fetch, list(FEEDS.items()) + list(CALENDARS.items())))
    news, events, coverage = [], [], {}
    for name, document, error in documents:
        try:
            if error and name != 'BEA': raise ValueError(error)
            if name in FEEDS: news.extend(parse_feed(document, name, now))
            else:
                parsed = bea_events(document, now) if name == 'BEA' else parse_bls(document)
                events.extend(parsed)
                coverage[name] = 'verified'
        except Exception:
            if name in CALENDARS: coverage[name] = 'unavailable'
    upcoming = []
    for event in events:
        start = datetime.fromisoformat(event['starts_at'])
        if now <= start <= now + timedelta(days=7):
            why, watch = event_context(event['event'])
            upcoming.append(dict(event, why_it_matters=why, watch=watch))
    upcoming.sort(key=lambda row: row['starts_at'])
    return dict(news=news, calendar=upcoming[:10], calendar_coverage=coverage,
                checked_at=now.isoformat(), version='briefing-evidence-v1')


def story_context(story):
    text = (story.get('title', '') + ' ' + story.get('summary', '')).lower()
    if re.search(r'\b(rate|rates|fed|treasury|inflation|cpi|pce|central bank)\b', text):
        return 'Rates and inflation', 'Changes in interest rates affect equity discount rates and financing conditions.', 'Watch Treasury yields, credit spreads and whether SPY can sustain its trend levels.'
    if re.search(r'\b(bitcoin|ethereum|crypto|stablecoin|digital asset)\b', text):
        return 'Digital assets', 'Policy, funding and demand developments can affect crypto risk appetite.', 'Compare the news with Bitcoin trend, ETH/BTC and sentiment; price confirmation remains separate.'
    if re.search(r'\b(oil|energy|tariff|trade|supply)\b', text):
        return 'Costs and trade', 'Input costs and trade conditions transmit into margins, inflation and growth.', 'Monitor inflation expectations, exposed sectors and broad-market participation.'
    if re.search(r'\b(job|jobs|payroll|unemployment|gdp|growth)\b', text):
        return 'Growth and labor', 'Economic demand and labor conditions shape the earnings and credit backdrop.', 'Watch breadth and high-yield credit for confirmation rather than reacting to one headline.'
    return 'Equity and credit conditions', 'Company and market developments matter when they change earnings expectations or risk appetite.', 'Watch whether the move broadens beyond the headline and holds through subsequent sessions.'


def retain_verified_macro(macro, snapshots, limits, now=None):
    """Retain dated, still-valid source observations when a download fails.

    Cache age never substitutes for observation age; dates, source and paired prior
    unemployment remain attached to their original saved observation.
    """
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(ET_ZONE).date()
    result = dict(macro, observations=dict(macro.get('observations') or {}))
    for key, max_age in limits.items():
        current = result.get(key)
        stamp = (result['observations'].get(key) or {}).get('observed_at')
        try: current_date = datetime.fromisoformat(str(stamp).replace('Z','+00:00')).date()
        except (TypeError,ValueError): current_date = None
        for snapshot in snapshots.values():
            cached = snapshot.get('macro') or {}
            lineage = (cached.get('observations') or {}).get(key) or {}
            try: observed = datetime.fromisoformat(str(lineage.get('observed_at')).replace('Z','+00:00')).date()
            except (TypeError,ValueError): continue
            value = cached.get(key)
            import math
            if not isinstance(value,(int,float)) or not math.isfinite(value) or not 0 <= (today-observed).days <= max_age:
                continue
            if current is not None and current_date is not None and current_date >= observed:
                continue
            result[key] = current = value
            current_date = observed
            result['observations'][key] = dict(lineage, retrieval='retained_verified_observation',
                retained_from_snapshot=snapshot.get('generated_at'), retrieval_checked_at=now.isoformat())
            if key == 'unemployment': result['unemployment_previous'] = cached.get('unemployment_previous')
    return result


class FredRecentTable(HTMLParser):
    def __init__(self):
        super().__init__(); self.active=False; self.rows=[]; self.row=None; self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag=='table' and dict(attrs).get('id')=='recent-obs': self.active=True
        if not self.active:return
        if tag=='tr':self.row=[]
        if tag=='td':self.cell=[]
    def handle_data(self,data):
        if self.active and self.cell is not None:self.cell.append(data)
    def handle_endtag(self,tag):
        if not self.active:return
        if tag=='td' and self.cell is not None:
            if self.row is not None:self.row.append(''.join(self.cell).strip())
            self.cell=None
        if tag=='tr' and self.row:self.rows.append(self.row);self.row=None
        if tag=='table':self.active=False


def parse_fred_recent(document,series_id,limit=24):
    import math
    parser=FredRecentTable();parser.feed(document)
    rows=[]
    for cells in parser.rows:
        if len(cells)<2:continue
        stamp=cells[0].strip(': \u00a0')
        try:
            observed=datetime.strptime(stamp,'%Y-%m-%d').date().isoformat()
            value=float(cells[1].replace(',',''))
        except ValueError:continue
        if math.isfinite(value):rows.append(dict(observed_at=observed,value=value,source='FRED',series_id=series_id,retrieval='published_recent_observations'))
    return sorted(rows,key=lambda row:row['observed_at'])[-limit:]


def fred_recent_observations(series_id, limit=24):
    """Read FRED's published table with the standard, TLS-verified curl client.

    FRED currently rejects CSV requests and stalls this runtime's urllib page
    client. curl is supplied by the GitHub worker image; no browser impersonation,
    credentials, private endpoints or disabled certificate verification are used.
    """
    import subprocess
    if not re.fullmatch(r'[A-Z0-9_]+', series_id): return []
    try:
        response = subprocess.run(['curl','--fail','--silent','--show-error',
            '--max-time','15','--max-filesize','1000000',
            f'https://fred.stlouisfed.org/series/{series_id}'],
            capture_output=True,text=True,check=True,timeout=18)
        return parse_fred_recent(response.stdout,series_id,limit)
    except (subprocess.SubprocessError, OSError):
        return []
