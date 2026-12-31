"""Free sources with dated membership evidence and bounded price downloads."""
import concurrent.futures
import hashlib
import io
import json
import re
import ssl
import time
import urllib.request
from datetime import datetime, timezone

HOLDINGS_URL = "https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-spy.xlsx"
MEMBERS_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"


def download(url):
    import certifi
    request = urllib.request.Request(url, headers={"User-Agent": "TradingDeskResearch/1.0 (public annual research)"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=25, context=ssl.create_default_context(cafile=certifi.where())) as response:
                return response.read(8_000_000)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def parse_holdings(content, expected_date):
    import openpyxl
    rows = list(openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True).active.values)
    stamp = next((str(row[1]) for row in rows[:10] if row[0] == "Holdings:"), "")
    actual = datetime.strptime(stamp, "As of %d-%b-%Y").date().isoformat()
    if actual != expected_date:
        raise ValueError("Official holdings have not reached the formation date")
    header = next(i for i, row in enumerate(rows[:15]) if row[0] == "Name" and row[1] == "Ticker")
    symbols, total_weight = [], 0.0
    for row in rows[header+1:]:
        symbol, weight = row[1], row[4]
        if isinstance(symbol, str) and re.fullmatch(r"[A-Z]{1,6}(?:[.-][A-Z])?", symbol) and isinstance(weight, (int, float)) and weight > 0 and row[7] == "USD":
            symbols.append(symbol.replace("-", "."))
            total_weight += weight
    if not 500 <= len(symbols) <= 510 or len(set(symbols)) != len(symbols) or not 98 <= total_weight <= 101:
        raise ValueError("Incomplete official equity holdings")
    return sorted(symbols)


def universe(expected_date):
    import pandas as pd
    content = download(HOLDINGS_URL)
    symbols = parse_holdings(content, expected_date)
    tables = pd.read_html(io.StringIO(download(MEMBERS_URL).decode()), attrs={"id": "constituents"})
    members = sorted(tables[0]["Symbol"].astype(str).str.replace("-", ".", regex=False).tolist())
    if symbols != members:
        raise ValueError("Dated SPY holdings and S&P 500 constituent list do not agree")
    return {"as_of": expected_date, "symbols": symbols,
            "source": "Year-end State Street SPY equity holdings, cross-checked against the S&P 500 constituent table on Wikipedia",
            "holdings_url": HOLDINGS_URL, "constituents_url": MEMBERS_URL,
            "sha256": hashlib.sha256(content).hexdigest(), "collected_at": datetime.now(timezone.utc).isoformat()}


def price(ticker, baseline, formation):
    from urllib.parse import quote, urlencode
    from datetime import timedelta
    start = datetime.fromisoformat(baseline).replace(tzinfo=timezone.utc)
    end = datetime.fromisoformat(formation).replace(tzinfo=timezone.utc) + timedelta(days=2)
    query = urlencode({"period1": int(start.timestamp()), "period2": int(end.timestamp()), "interval": "1d", "events": "div,splits"})
    raw = json.loads(download("https://query1.finance.yahoo.com/v8/finance/chart/" + quote(ticker.replace(".", "-"), safe="") + "?" + query))
    result = raw["chart"]["result"][0]
    adjusted = result["indicators"]["adjclose"][0]["adjclose"]
    observations = {}
    for stamp, value in zip(result.get("timestamp", []), adjusted, strict=True):
        day = datetime.fromtimestamp(stamp, timezone.utc).date().isoformat()
        if baseline <= day <= formation and value is not None:
            observations[day] = value
    first = result.get("meta", {}).get("firstTradeDate")
    return {"adjusted_closes": observations,
            "first_trade_date": datetime.fromtimestamp(first, timezone.utc).date().isoformat() if first else None}


def prices(symbols, baseline, formation):
    def one(ticker):
        try:
            return ticker, price(ticker, baseline, formation)
        except Exception:
            return ticker, {}  # rank() blocks publication if any constituent is unresolved.
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        return dict(executor.map(one, symbols))
