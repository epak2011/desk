"""Trading Desk background worker.

Run locally:
    python worker.py --once
    python worker.py --drain --max-jobs 25

Run on a hosted worker:
    python worker.py --loop --sleep 10

This is deliberately not a Streamlit script. It processes queued jobs from
Supabase and writes durable results back to tables the UI can read quickly.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import ssl
import time
import urllib.parse
import urllib.error
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import yfinance as yf
import certifi

import backend_layer as backend
import canonical_alerts
import decision_contract
import engine_candidates
import data_trust
import engine_evaluation
import market_freshness
import market_news
import crypto_regime
import ism_data
import email_delivery
import market_briefing
import market_briefing_sources
import market_briefing_research
import notification_engine
import unsubscribe
from pm_view import _messages_create, _dossier_contract_issues, get_decision_dossier, get_pm_view
import tactical
import missing_history
import idea_discovery
import user_state_store
import research_event_store
import research_protocol
from pathlib import Path


SCHEDULED_SAFE_JOB_TYPES = [
    "market_snapshot",
    "watchlist_market_scan",
    "market_regime_daily",
    "repair_missing_data",
    "full_report",
    "idea_discovery",
]
SCHEDULED_SAFE_RUNTIME_SECONDS = 240
LEGACY_IGNORED_JOB_TYPES = {"pm_memo"}
OUTCOME_SCORE_VERSION = engine_evaluation.EVALUATION_VERSION
OUTCOME_MIN_AGE_DAYS = 7
RULE_ENGINE_VERSION = "rules-2026.12-b"
CRYPTO_REGIME_MODEL_VERSION = "crypto-cycle-2026.09.08-a"
MARKET_REGIME_SCHEMA_VERSION = 5


REGIME_NEWS_QUERIES = {
    "economy": (
        "Federal Reserve OR inflation OR CPI OR PCE OR payrolls OR unemployment OR GDP "
        "OR Treasury yields OR economic growth when:3d"
    ),
    "markets": (
        "S&P 500 OR Nasdaq OR stocks OR credit spreads OR bond market OR VIX "
        "OR earnings outlook OR oil price when:3d"
    ),
    "crypto_policy": (
        'crypto regulation OR digital asset policy OR "CLARITY Act" OR "Digital Asset Market Clarity Act" '
        "OR stablecoin legislation OR SEC crypto OR CFTC crypto when:7d"
    ),
    "crypto_markets": (
        "Bitcoin OR Ethereum OR crypto ETF OR stablecoin OR digital asset market "
        "OR crypto liquidity OR institutional crypto when:3d"
    ),
}

_NEWS_IMPACT_TERMS = {
    "federal reserve": 5, "rate cut": 5, "rate hike": 5, "inflation": 4,
    "payroll": 4, "unemployment": 4, "gdp": 4, "treasury": 3,
    "credit spread": 4, "earnings": 2, "oil": 2, "tariff": 3,
    "clarity act": 6, "digital asset market clarity": 6, "stablecoin": 4,
    "sec": 3, "cftc": 3, "bitcoin": 3, "ethereum": 3, "crypto etf": 4,
}

_NEWS_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has",
    "in", "is", "it", "its", "of", "on", "or", "that", "the", "this", "to",
    "with", "after", "before", "amid", "says", "new", "update", "updates",
}


def _news_title_tokens(title: str) -> set[str]:
    title = str(title or "").lower().replace("federal reserve", "fed").replace("global assets", "markets")
    title = re.sub(r"\s+-\s+[^-]{2,60}$", "", title)
    return {
        token for token in re.findall(r"[a-z0-9]+", title)
        if len(token) > 2 and token not in _NEWS_STOPWORDS
    }


def _same_news_event(left: dict, right: dict) -> bool:
    a, b = _news_title_tokens(left.get("title")), _news_title_tokens(right.get("title"))
    if not a or not b:
        return False
    shared = len(a & b)
    same_category = left.get("category") == right.get("category")
    return (
        shared >= 4 and (shared / min(len(a), len(b)) >= 0.42 or shared / len(a | b) >= 0.34)
    ) or (same_category and shared >= 3)


def _select_top_regime_news(stories: list[dict], *, limit: int = 5) -> list[dict]:
    """Collapse syndicated variants and return a small, high-signal news slate."""
    def publishable(story: dict) -> bool:
        title = str(story.get("title") or "").strip()
        source = str(story.get("source") or "").strip()
        return bool(
            title
            and market_news.is_us_or_global_market_story(story)
            and not re.match(r"^(how|what|why|who|watch|is|are|buy|sell)\b", title, re.I)
            and not re.search(r":\s*what\b", title, re.I)
            and not re.search(r"\b(may|could|outlook)\b|lessons from history", title, re.I)
            and ".." not in title
            and (not source or source.isascii())
        )

    ranked = sorted(
        [story for story in stories if publishable(story)],
        key=lambda row: (row.get("impact_score") or 0, row.get("published_at") or ""),
        reverse=True,
    )
    clusters: list[list[dict]] = []
    for story in ranked:
        cluster = next((group for group in clusters if _same_news_event(story, group[0])), None)
        if cluster is None:
            clusters.append([story])
        else:
            cluster.append(story)

    representatives = []
    for cluster in clusters:
        best = max(
            cluster,
            key=lambda row: (bool(row.get("summary")), row.get("impact_score") or 0, row.get("published_at") or ""),
        )
        representatives.append({
            **best,
            "related_source_count": len({row.get("source") for row in cluster if row.get("source")}),
        })
    representatives.sort(
        key=lambda row: (row.get("impact_score") or 0, row.get("published_at") or ""),
        reverse=True,
    )

    selected, category_counts, crypto_count = [], {}, 0
    for story in representatives:
        category = str(story.get("category") or "other")
        category_limit = 1 if category == "crypto_policy" else 2
        if category_counts.get(category, 0) >= category_limit:
            continue
        if category.startswith("crypto") and crypto_count >= 2:
            continue
        selected.append(story)
        category_counts[category] = category_counts.get(category, 0) + 1
        if category.startswith("crypto"):
            crypto_count += 1
        if len(selected) >= max(1, int(limit)):
            break
    return selected


def _fetch_regime_news(*, per_topic: int = 5) -> tuple[list[dict], dict]:
    """Collect and rank fresh market-moving news across the regime's full remit."""
    def _fetch_topic(topic: str, query: str) -> tuple[str, list[dict], str | None]:
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({
            "q": query, "hl": "en-US", "gl": "US", "ceid": "US:en",
        })
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "TradingDesk/1.0"})
            tls_context = ssl.create_default_context(cafile=certifi.where())
            with urllib.request.urlopen(request, timeout=8, context=tls_context) as response:
                root = ET.fromstring(response.read())
            stories = []
            for item in root.findall("./channel/item")[: per_topic * 3]:
                title = " ".join((item.findtext("title") or "").split())
                link = (item.findtext("link") or "").strip()
                published_raw = (item.findtext("pubDate") or "").strip()
                source_node = item.find("source")
                source = " ".join(((source_node.text if source_node is not None else "") or "").split())
                if not title or not link:
                    continue
                try:
                    published_at = parsedate_to_datetime(published_raw).astimezone(timezone.utc).isoformat(timespec="seconds")
                except Exception:
                    published_at = None
                lowered = title.lower()
                impact_score = sum(weight for term, weight in _NEWS_IMPACT_TERMS.items() if term in lowered)
                stories.append({
                    "title": title, "url": link, "source": source or "Google News",
                    "published_at": published_at, "category": topic,
                    "impact_score": impact_score,
                })
            stories.sort(key=lambda row: (row["impact_score"], row.get("published_at") or ""), reverse=True)
            return topic, stories[:per_topic], None
        except Exception as exc:
            return topic, [], str(exc)[:180]

    collected, errors = [], {}
    with ThreadPoolExecutor(max_workers=len(REGIME_NEWS_QUERIES)) as pool:
        futures = [pool.submit(_fetch_topic, topic, query) for topic, query in REGIME_NEWS_QUERIES.items()]
        for future in as_completed(futures):
            topic, stories, error = future.result()
            collected.extend(stories)
            if error:
                errors[topic] = error

    return _select_top_regime_news(collected, limit=5), errors


def _series_snapshot(frame, ticker: str) -> dict:
    frame = _flatten_yfinance(frame, ticker)
    if frame is None or frame.empty or "Close" not in frame:
        raise RuntimeError(f"No market history returned for {ticker}")
    close = frame["Close"].dropna()
    if len(close) < 50:
        raise RuntimeError(f"Insufficient market history returned for {ticker}")
    last = float(close.iloc[-1])
    previous = float(close.iloc[-2])
    ma20 = float(close.tail(20).mean())
    ma50 = float(close.tail(50).mean())
    ma200 = float(close.tail(200).mean()) if len(close) >= 200 else None
    peak5 = float(close.tail(5).max()) if len(close) >= 5 else None
    return {
        "last": round(last, 4),
        "observed_at": close.index[-1].date().isoformat(),
        "source": "Yahoo Finance adjusted daily history",
        "change_pct": round((last / previous - 1) * 100, 4) if previous else None,
        "return_5d_pct": round((last / float(close.iloc[-6]) - 1) * 100, 4) if len(close) >= 6 else None,
        "return_20d_pct": round((last / float(close.iloc[-21]) - 1) * 100, 4) if len(close) >= 21 else None,
        "peak_5d": round(peak5, 4) if peak5 is not None else None,
        "drop_from_5d_peak_pct": round((peak5 / last - 1) * 100, 4) if peak5 and last else None,
        "vs_20d_pct": round((last / ma20 - 1) * 100, 4),
        "vs_50d_pct": round((last / ma50 - 1) * 100, 4),
        "vs_200d_pct": round((last / ma200 - 1) * 100, 4) if ma200 else None,
    }


def _fred_observations(series_id: str, limit: int = 24) -> list[dict]:
    """Keep observation dates; a new download must not make old data fresh."""
    import pandas as pd
    for attempt in range(3):
        try:
            request = urllib.request.Request(
                f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={urllib.parse.quote(series_id)}&cosd={(date.today() - timedelta(days=730)).isoformat()}"
            )
            with urllib.request.urlopen(request, timeout=20, context=ssl.create_default_context(cafile=certifi.where())) as response:
                frame = pd.read_csv(response)
            date_column = frame.columns[0]
            frame[series_id] = pd.to_numeric(frame[series_id], errors="coerce")
            return [{"observed_at": str(row[date_column])[:10], "value": float(row[series_id]),
                     "source": "FRED", "series_id": series_id}
                    for _, row in frame.dropna(subset=[series_id]).tail(limit).iterrows()]
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404):
                break  # Use FRED's public recent-observations page instead.
        except Exception:
            continue
    try:
        return market_briefing_sources.fred_recent_observations(series_id, limit)
    except Exception:
        return []


def _fred_values(series_id: str, limit: int = 24) -> list[float]:
    return [row["value"] for row in _fred_observations(series_id, limit)]


def _fear_greed_observation() -> dict:
    try:
        request = urllib.request.Request("https://api.alternative.me/fng/", headers={"User-Agent": "TradingDesk/1.0"})
        with urllib.request.urlopen(request, timeout=5, context=ssl.create_default_context(cafile=certifi.where())) as response:
            item = (json.loads(response.read().decode("utf-8")).get("data") or [{}])[0]
        observed = datetime.fromtimestamp(int(item["timestamp"]), timezone.utc)
        if not 0 <= (datetime.now(timezone.utc) - observed).total_seconds() <= 3 * 86400:
            return {}
        return {"value": int(item["value"]), "label": str(item.get("value_classification") or ""),
                "observed_at": observed.isoformat(), "source": "Alternative.me crypto sentiment proxy"}
    except Exception:
        return {}


def _fear_greed_value() -> tuple[int | None, str | None]:
    item = _fear_greed_observation()
    return item.get("value"), item.get("label")


def _macro_regime_inputs() -> dict:
    ism_rows = ism_data.manufacturing_pmi_rows()
    series_names = {
        "unemployment": "UNRATE", "hy_oas_bps": "BAMLH0A0HYM2", "yield_curve_bps": "T10Y2Y",
        "fed_now": "WALCL", "rrp_now": "WLRRAL", "tga_now": "WTREGEN"}
    # Independent downloads share a bounded retry budget instead of serial timeouts.
    with ThreadPoolExecutor(max_workers=6) as pool:
        downloaded = pool.map(_fred_observations, series_names.values())
        series = dict(zip(series_names, downloaded))
    result, observations = {}, {}
    for key, rows in series.items():
        multiplier = 100 if key in {"hy_oas_bps", "yield_curve_bps"} else 1
        result[key] = rows[-1]["value"] * multiplier if rows else None
        if rows:
            observations[key] = {k: v for k, v in rows[-1].items() if k != "value"}
        previous_key = "unemployment_previous" if key == "unemployment" else key.replace("_now", "_previous")
        if previous_key != key:
            result[previous_key] = rows[-2]["value"] if len(rows) >= 2 else None
    result["ism"] = ism_rows[-1]["value"] if ism_rows else None
    if ism_rows:
        observations["ism"] = {"observed_at": ism_rows[-1]["date"], "source": "ISM Manufacturing report"}
    fear = _fear_greed_observation()
    result["fear_greed"], result["fear_greed_label"] = fear.get("value"), fear.get("label")
    if fear:
        observations["fear_greed"] = {k: v for k, v in fear.items() if k not in {"value", "label"}}
    result["observations"] = observations
    return result


def _streamlit_regime_score(*, assets: dict, macro: dict) -> dict:
    """Canonical 2–12 week score ported from Streamlit's Market Regime engine."""
    spy, vix = assets.get("SPY", {}), assets.get("^VIX", {})
    spx20, spx50 = spy.get("vs_20d_pct"), spy.get("vs_50d_pct")
    ret5, ret20 = spy.get("return_5d_pct"), spy.get("return_20d_pct")
    vix_level, vix_peak5, vix_drop5 = vix.get("last"), vix.get("peak_5d"), vix.get("drop_from_5d_peak_pct")
    hy_bps, fg = macro.get("hy_oas_bps"), macro.get("fear_greed")
    ism = macro.get("ism")
    unemployment, unemployment_previous = macro.get("unemployment"), macro.get("unemployment_previous")
    t1 = "UNKNOWN" if ism is None else "WARNING" if ism < 50 else "CLEAR"
    rising = unemployment is not None and unemployment_previous is not None and unemployment > unemployment_previous
    falling = unemployment is not None and unemployment_previous is not None and unemployment < unemployment_previous
    if unemployment is None or unemployment_previous is None:
        t2 = "UNKNOWN"
    elif unemployment >= 4.2 and rising:
        t2 = "FIRING"
    elif unemployment is not None and unemployment >= 4.2 and falling:
        t2 = "RETREATING"
    elif unemployment is not None and unemployment >= 4.0 and rising:
        t2 = "APPROACHING"
    else:
        t2 = "CLEAR"
    if hy_bps is None:
        t3 = "UNKNOWN"
    elif hy_bps >= 600:
        t3 = "FIRING"
    elif hy_bps is not None and hy_bps >= 450:
        t3 = "ELEVATED"
    else:
        t3 = "CLEAR"
    curve = macro.get("yield_curve_bps")
    curve_state = "UNKNOWN" if curve is None else "INVERTED" if curve is not None and curve < 0 else "FLAT" if curve is not None and curve < 50 else "STEEPENING"

    score, drivers, risks = 0, [], []
    if spx20 is not None and spx50 is not None:
        if spx20 > 0 and spx50 > 0:
            score += 2; drivers.append("SPX above 20d/50d")
        elif spx50 > 0:
            score += 1; drivers.append("SPX above 50d")
        elif spx20 < 0 and spx50 < 0:
            score -= 2; risks.append("SPX below 20d/50d")
        else:
            score -= 1; risks.append("SPX trend mixed")
    if hy_bps is not None:
        if hy_bps < 350:
            score += 1; drivers.append("credit calm")
        elif hy_bps >= 475:
            score -= 2; risks.append("credit stress rising")
        elif hy_bps >= 400:
            score -= 1; risks.append("credit spreads elevated")
    if vix_peak5 is not None and vix_drop5 is not None and vix_peak5 >= 25 and vix_drop5 >= 20:
        score += 1; drivers.append("volatility compressed after stress")
    elif vix_level is not None and vix_level > 35:
        score -= 2; risks.append("VIX panic active")
    elif vix_level is not None and vix_level > 25:
        score -= 1; risks.append("VIX elevated")
    if fg is not None and fg <= 25 and ret5 is not None and ret5 > 0:
        score += 1; drivers.append("fear despite price recovery")
    elif fg is not None and fg >= 75 and ret20 is not None and ret20 > 5:
        score -= 1; risks.append("sentiment stretched")
    if t1 == "WARNING":
        score -= 3; risks.append("T1 macro trigger fired")
    elif curve_state == "INVERTED" and t1 == "CLEAR":
        score -= 1; risks.append("curve inverted")

    window = "Favorable" if score >= 3 else "Mixed" if score >= 0 else "Unfavorable"
    cluster_n = int(vix_level is not None and vix_level > 35) + int(fg is not None and fg < 25)
    if cluster_n >= 2:
        timing = "Add weakness"
    elif fg is not None and fg >= 75:
        timing = "Wait"
    elif spx20 is not None and spx20 > 3:
        timing = "Wait"
    elif spx20 is not None and spx20 < 0 and spx50 is not None and spx50 > 0:
        timing = "Pullback watch"
    elif (vix_peak5 is not None and vix_drop5 is not None and vix_peak5 >= 25 and vix_drop5 >= 20) or (fg is not None and fg <= 35 and ret5 is not None and ret5 > 0):
        timing = "Acceptable"
    else:
        timing = "Neutral"
    action = "Avoid" if window == "Unfavorable" else "Hold Off" if window == "Mixed" else "Wait" if timing in {"Wait", "Pullback watch"} else "Enter"
    return {"score": score, "window": window, "timing": timing, "action": action, "drivers": drivers, "risks": risks,
            "signals": {"t1_ism": t1, "t2_unemployment": t2, "t3_hy_oas": t3, "yield_curve": curve_state}}


def _crypto_regime_snapshot(frame, eth_frame=None, ethbtc_frame=None, *, fear_greed=None,
                            fear_greed_label=None, portfolio_stance="Neutral") -> dict:
    """Return the complete canonical crypto contract used by every client."""
    frame = _flatten_yfinance(frame, "BTC-USD")
    if frame is None or frame.empty or "Close" not in frame:
        return {}
    close = frame["Close"].dropna()
    if len(close) < 200:
        return {}
    price = float(close.iloc[-1])
    ma20 = float(close.tail(20).mean())
    ma50 = float(close.tail(50).mean())
    ma200 = float(close.tail(200).mean())
    peak = float(close.max())
    vs20 = (price / ma20 - 1) * 100 if ma20 else None
    vs50 = (price / ma50 - 1) * 100 if ma50 else None
    vs200 = (price / ma200 - 1) * 100 if ma200 else None
    drawdown = (price / peak - 1) * 100 if peak else None
    return90 = (price / float(close.iloc[-90]) - 1) * 100 if len(close) >= 90 else None
    def return_pct(days):
        return (price / float(close.iloc[-(days + 1)]) - 1) * 100 if len(close) >= days + 1 else None
    eth = _flatten_yfinance(eth_frame, "ETH-USD")
    eth_close = eth["Close"].dropna() if eth is not None and not eth.empty and "Close" in eth else None
    eth_price = float(eth_close.iloc[-1]) if eth_close is not None and len(eth_close) else None
    eth_return_1d = (eth_price / float(eth_close.iloc[-2]) - 1) * 100 if eth_close is not None and len(eth_close) >= 2 else None
    pair = _flatten_yfinance(ethbtc_frame, "ETH-BTC")
    pair_close = pair["Close"].dropna() if pair is not None and not pair.empty and "Close" in pair else None
    ethbtc_now = float(pair_close.iloc[-1]) if pair_close is not None and len(pair_close) else None
    ethbtc_change = ((ethbtc_now / float(pair_close.tail(30).mean()) - 1) * 100
                     if pair_close is not None and len(pair_close) >= 20 else None)
    btc_dominance = 55.0
    assessment = crypto_regime.assess(
        btc_vs_200=vs200, btc_vs_20=vs20, drawdown_cycle=drawdown,
        return_90=return90, fear_greed=fear_greed,
        ethbtc_change=ethbtc_change, btc_dominance=btc_dominance,
        portfolio_stance=portfolio_stance,
    )
    return {
        **assessment,
        "medium_term_trend": assessment["trend"],
        "tactical_timing": assessment["tactical_phase"],
        "metrics": {
            "btc_price": round(price, 4),
            "btc_return_1d_pct": round(return_pct(1), 4) if return_pct(1) is not None else None,
            "btc_return_5d_pct": round(return_pct(5), 4) if return_pct(5) is not None else None,
            "btc_return_20d_pct": round(return_pct(20), 4) if return_pct(20) is not None else None,
            "price": round(price, 4), "vs_20d_pct": round(vs20, 4),
            "vs_50d_pct": round(vs50, 4), "vs_200d_pct": round(vs200, 4),
            "drawdown_from_2y_high_pct": round(drawdown, 4),
            "return_90d_pct": round(return90, 4) if return90 is not None else None,
            "eth_price": round(eth_price, 4) if eth_price is not None else None,
            "eth_return_1d_pct": round(eth_return_1d, 4) if eth_return_1d is not None else None,
            "eth_btc": round(ethbtc_now, 6) if ethbtc_now is not None else None,
            "eth_btc_vs_30d_pct": round(ethbtc_change, 4) if ethbtc_change is not None else None,
            "btc_dominance_pct": btc_dominance,
            "btc_dominance_is_estimate": True,
            "fear_greed": fear_greed,
            "fear_greed_label": fear_greed_label,
        },
        "model_version": CRYPTO_REGIME_MODEL_VERSION,
    }


def _level_from_distance(asset: dict, key: str):
    """Recover a moving-average level from price and its percentage distance."""
    last, distance = asset.get("last"), asset.get(key)
    if last is None or distance is None or float(distance) <= -99.9:
        return None
    return float(last) / (1 + float(distance) / 100)


def _regime_decision_context(*, stance: str, score: int, assets: dict, errors: dict, previous: dict | None = None,
                             canonical: dict | None = None, macro: dict | None = None) -> dict:
    """Build the complete, client-safe Market Regime narrative from saved inputs."""
    previous = previous or {}
    canonical, macro = canonical or {}, macro or {}
    spy, qqq = assets.get("SPY", {}), assets.get("QQQ", {})
    rsp, hyg, vix = assets.get("RSP", {}), assets.get("HYG", {}), assets.get("^VIX", {})
    label = canonical.get("window") or ("Favorable" if score >= 3 else "Unfavorable" if score < 0 else "Mixed")
    action_label = canonical.get("action") or ("Enter" if label == "Favorable" else "Avoid" if label == "Unfavorable" else "Hold Off")
    action = {"Enter": "enter", "Wait": "wait", "Hold Off": "hold_off", "Avoid": "avoid"}.get(action_label, "hold_off")
    favorable = label == "Favorable"
    defensive = label == "Unfavorable"
    above_20 = (spy.get("vs_20d_pct") or 0) > 0
    above_50 = (spy.get("vs_50d_pct") or 0) > 0
    breadth_gap = (rsp.get("return_20d_pct") or 0) - (spy.get("return_20d_pct") or 0)
    credit_20 = hyg.get("return_20d_pct")
    vix_level = vix.get("last")
    timing = canonical.get("timing") or "Neutral"

    prior_score = previous.get("score")
    prior_stance = previous.get("portfolio_stance")
    if prior_score is None:
        change_label = "First comparable snapshot"
        change_detail = "No prior saved regime snapshot is available for a day-over-day comparison."
    else:
        delta = score - int(prior_score)
        change_label = "Improved" if delta > 0 else "Weakened" if delta < 0 else "Unchanged"
        change_detail = (
            f"The stance moved from {prior_stance or 'the prior reading'} to {stance}; the score changed {delta:+d} to {score}."
            if delta else f"The {stance} stance and score of {score} are unchanged from the prior snapshot."
        )

    # Interpret observed conditions without inventing a daily move or news catalyst.
    d20, d50 = spy.get("vs_20d_pct"), spy.get("vs_50d_pct")
    if d20 is None or d50 is None:
        trend_text = "Trend confirmation is incomplete because a required moving-average reading is unavailable."
    elif above_20 and not above_50:
        trend_text = "The short-term recovery has not yet repaired the broader trend: SPY is above its 20-day average but still below its 50-day average."
    elif above_20 and above_50:
        trend_text = "SPY is holding above both its 20-day and 50-day averages, providing a constructive trend backdrop."
    elif not above_20 and above_50:
        trend_text = "SPY has slipped below its short-term trend, but its 50-day average still provides broader trend support."
    else:
        trend_text = "SPY is below both its 20-day and 50-day averages, so the trend does not yet support broad new exposure."
    if rsp.get("return_20d_pct") is None or spy.get("return_20d_pct") is None:
        breadth_text = "Participation cannot be confirmed from the available breadth readings."
    elif breadth_gap < -1:
        breadth_text = "Equal-weight stocks are lagging the index, so the strength is not broadly shared."
    elif breadth_gap >= 0:
        breadth_text = "Equal-weight stocks are keeping pace with the index, supporting broader participation."
    else:
        breadth_text = "Equal-weight stocks are slightly behind the index; participation is not providing strong confirmation."
    volatility_text = ("Volatility confirmation is unavailable." if vix_level is None else
                       "VIX is below the framework's stress threshold; that alone does not establish an attractive entry." if vix_level < 30 else
                       "VIX is at or above the framework's stress threshold, adding a reason for caution.")
    posture = ("The engine favors adding selectively, with individual stock triggers still required." if favorable else
               "The engine favors avoiding new exposure until conditions improve." if defensive else
               "The engine remains mixed: be selective rather than treating the recovery as a broad buying signal.")
    watch = "A recovery above the 50-day average with stronger participation would address the current gaps." if d50 is not None and not above_50 else "Watch whether trend support and participation hold together."
    why_today = " ".join((trend_text, breadth_text, volatility_text, posture, watch))

    drivers, risks = list(canonical.get("drivers") or []), list(canonical.get("risks") or [])
    if not drivers and not risks:
        (drivers if above_50 else risks).append(f"SPY is {'above' if above_50 else 'below'} its 50-day trend.")

    spy20, spy50 = _level_from_distance(spy, "vs_20d_pct"), _level_from_distance(spy, "vs_50d_pct")
    triggers = []
    if spy20 is not None and spy50 is not None:
        if above_20 and above_50:
            triggers.append(f"SPY closes below ${max(spy20, spy50):,.2f} and then loses ${min(spy20, spy50):,.2f}: broad trend support is failing; stop adding marginal exposure.")
        else:
            triggers.append(f"SPY reclaims ${max(spy20, spy50):,.2f}: trend repair improves the case for selective new exposure.")
    triggers.extend([
        "Equal-weight RSP lags SPY by more than 1 percentage point over 20 sessions: participation is narrowing; favor stronger setups.",
        "High-yield credit falls more than 1% over 20 sessions: credit is no longer confirming risk appetite; reduce marginal cyclicals.",
        "VIX rises through 30: volatility stress is material; tighten risk and avoid chasing entries.",
    ])
    highlights = []
    for symbol, label_name in (("SPY", "S&P 500"), ("QQQ", "Nasdaq 100"), ("RSP", "Equal-weight breadth"), ("HYG", "High-yield credit"), ("^VIX", "Volatility"), ("BTC-USD", "Bitcoin")):
        item = assets.get(symbol) or {}
        if item.get("last") is not None:
            highlights.append({"symbol": symbol, "label": label_name, "value": item["last"], "change_pct": item.get("change_pct"), "return_20d_pct": item.get("return_20d_pct"), "vs_50d_pct": item.get("vs_50d_pct")})
    forward_watch = [
        {"title": "Broad trend", "body": "Watch whether SPY holds its 20-day and 50-day averages; those levels govern near-term execution."},
        {"title": "Breadth", "body": "RSP should keep pace with SPY. Persistent lag would make an index-led rally less dependable."},
        {"title": "Credit", "body": "HYG should remain stable. Weakening credit would challenge an otherwise constructive equity tape."},
        {"title": "Volatility", "body": "A VIX move through 30 would shift the focus from adding exposure to protecting capital."},
    ]
    return {
        "opportunity_action": action, "opportunity_label": label, "entry_timing": timing,
        "change_label": change_label, "change_detail": change_detail, "why_today": why_today,
        "market_highlights": highlights, "drivers": drivers, "risks": risks,
        "watch_triggers": triggers, "forward_watch": forward_watch,
        "data_trust": {"status": "caution" if errors else "trusted", "executable": "SPY" in assets, "issues": [f"{key}: unavailable" for key in errors]},
    }


def _claude_regime_context(*, snapshot: dict, fallback: str) -> tuple[str, str]:
    """Turn the deterministic regime snapshot into natural prose without changing its call."""
    api_key = _api_key()
    if not api_key:
        return fallback, "rules_fallback"
    try:
        from anthropic import Anthropic

        prompt_payload = {
            "opportunity_label": snapshot.get("opportunity_label"),
            "opportunity_action": snapshot.get("opportunity_action"),
            "entry_timing": snapshot.get("entry_timing"),
            "score": snapshot.get("score"),
            "change_label": snapshot.get("change_label"),
            "change_detail": snapshot.get("change_detail"),
            "drivers": snapshot.get("drivers"),
            "risks": snapshot.get("risks"),
            "assets": snapshot.get("assets"),
            "macro": snapshot.get("macro"),
            "news": snapshot.get("news"),
        }
        response = _messages_create(
            Anthropic(api_key=api_key),
            max_tokens=260,
            temperature=0.35,
            system=(
                "You write the daily market context for a serious retail-investor decision workstation. "
                "The deterministic rules engine is authoritative. Explain its output; never change, soften, "
                "upgrade, or contradict the supplied action, stance, score, or timing."
            ),
            messages=[{"role": "user", "content": (
                "Write one natural paragraph of 70-115 words explaining what matters in today's market tape "
                "and what it means for a portfolio. Synthesize the tension among trend, breadth, credit, "
                "volatility, sentiment, and macro conditions instead of reciting every field in order. Lead "
                "with the most important development or conflict. Mention numbers only when they sharpen the "
                "explanation. Use calm, factual plain English, vary sentence structure, and end with the practical "
                "posture. Avoid sensational or loaded adjectives such as dangerous, alarming, severe, or dramatic. "
                "Treat the supplied news as context, not as a replacement for the rules. Mention only stories that "
                "materially affect growth, inflation, rates, liquidity, risk appetite, or crypto conditions. Explain "
                "the market and portfolio implication instead of listing headlines. Do not use a heading, bullets, "
                "markdown, predictions, outside facts, news, or economic events that are not present in the payload. "
                "Do not call this investment advice. Return only the paragraph.\n\n"
                + json.dumps(prompt_payload, separators=(",", ":"), default=str)
            )}],
        )
        text = " ".join(
            str(getattr(block, "text", "") or "").strip()
            for block in getattr(response, "content", [])
        ).strip()
        word_count = len(text.split())
        if not text or word_count < 45 or word_count > 150 or "```" in text:
            raise ValueError("Claude returned invalid market-context prose")
        return text, "claude"
    except Exception:
        return fallback, "rules_fallback"


def refresh_market_regime_daily(payload: dict | None = None) -> dict:
    """Persist a deterministic daily market-regime snapshot for cheap UI/API reads."""
    symbols = ("SPY", "QQQ", "RSP", "HYG", "^VIX", "BTC-USD", "ETH-USD", "ETH-BTC")
    assets, errors = {}, {}
    frames = {}
    for symbol in symbols:
        try:
            frames[symbol] = _download_history(symbol)
            assets[symbol] = _series_snapshot(frames[symbol], symbol)
        except Exception as exc:
            errors[symbol] = str(exc)[:180]
    if "SPY" not in assets:
        raise RuntimeError(f"Regime refresh requires SPY history: {errors.get('SPY', 'unavailable')}")
    saved = backend.read_json_table("market_regime_daily", limit=14)
    macro = market_briefing_sources.retain_verified_macro(_macro_regime_inputs(),
        saved if isinstance(saved, dict) else {}, market_briefing.MACRO_LIMITS)
    news, news_errors = _fetch_regime_news()
    evidence = market_briefing_sources.collect()
    for story in evidence["news"]:
        story["impact_score"] = sum(weight for term, weight in _NEWS_IMPACT_TERMS.items() if term in story["title"].lower())
    news = _select_top_regime_news(news + evidence["news"], limit=5)
    canonical = _streamlit_regime_score(assets=assets, macro=macro)
    score = canonical["score"]
    stance = canonical["window"]
    reasons = list(canonical["drivers"] + canonical["risks"])
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    market_day = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    previous = next((row for day, row in saved.items() if day != market_day), {}) if isinstance(saved, dict) else {}
    result = {
        "schema_version": MARKET_REGIME_SCHEMA_VERSION,
        "generated_at": generated_at,
        "data_as_of": generated_at,
        "freshness": "fresh",
        "engine_version": RULE_ENGINE_VERSION,
        "day": market_day,
        "portfolio_stance": stance,
        "score": score,
        "reasons": reasons,
        "assets": assets,
        "errors": errors,
        "source": "worker_market_regime_v1",
        "macro": macro,
        "news": news,
        "news_errors": news_errors,
        "economic_calendar": evidence["calendar"],
        "calendar_coverage": evidence["calendar_coverage"],
        "briefing_evidence_checked_at": evidence["checked_at"],
        "signals": canonical["signals"],
        "crypto_regime": _crypto_regime_snapshot(
            frames.get("BTC-USD"), frames.get("ETH-USD"), frames.get("ETH-BTC"),
            fear_greed=macro.get("fear_greed"), fear_greed_label=macro.get("fear_greed_label"),
            portfolio_stance=stance,
        ),
    }
    result.update(_regime_decision_context(stance=stance, score=score, assets=assets, errors=errors, previous=previous, canonical=canonical, macro=macro))
    result["why_today_fallback"] = result["why_today"]
    # App and email use the same grounded explanation. Avoid unverified AI facts
    # and extra model calls in the recurring market refresh path.
    result["why_today_source"] = "rules_fallback"
    result["data_trust"] = market_briefing.audit_snapshot(result)
    if not result["data_trust"]["executable"]:
        result["freshness"] = "blocked"
        result["opportunity_action"] = "Data unavailable"
    if result["data_trust"]["executable"]:
        editorial = market_briefing_research.load_or_generate(result, "" if payload.get("skip_research_generation") else _api_key())
        result["briefing_editorial"] = editorial
        if editorial.get("status") == "ready":
            context = dict(editorial["daily_context"])
            # Context cache is daily; current signal metadata always comes from this snapshot.
            context["dc_watch_triggers"] = list(result.get("watch_triggers") or [])
            context["dc_change_status"] = result.get("change_label")
            result["daily_context"] = context
            result["news"] = [dict(story, title=story["headline"], summary=story["what_happened"],
                category={"Macro":"economy","Markets":"markets","Company":"markets","Sector":"markets","Geopolitics":"economy"}.get(story.get("category"),"markets"),
                impact_score=3-index, research_source="daily_context") for index,story in enumerate(context["dc_stories"])]
    result["snapshot_id"] = hashlib.sha256(json.dumps(result, sort_keys=True, default=str).encode()).hexdigest()[:24]
    backend.upsert_json_table("market_regime_daily", "day", result["day"], result, source=result["source"])
    return result


def repair_missing_data(payload: dict | None = None) -> dict:
    """Repair missing/stale durable market and rule rows without touching user data."""
    payload = payload or {}
    explicit = payload.get("tickers") or []
    requested = explicit or backend.enabled_watchlist_tickers(limit=250)
    candidates = [str(t or "").upper().strip() for t in requested if str(t or "").strip()]
    candidates = list(dict.fromkeys(candidates))
    if explicit:
        tickers = candidates
    else:
        markets = backend.read_json_table_many("market_snapshots", candidates)
        rules = backend.read_json_table_many("rule_outputs", candidates)
        tickers = []
        for ticker in candidates:
            market = markets.get(ticker) if isinstance(markets.get(ticker), dict) else {}
            rule = rules.get(ticker) if isinstance(rules.get(ticker), dict) else {}
            price = market.get("price") or market.get("last")
            if price is None or not rule.get("action"):
                tickers.append(ticker)
    repaired, errors = [], {}
    bench = _flatten_yfinance(_download_benchmark(), "SPY") if tickers else None
    for ticker in tickers:
        try:
            repaired.append(refresh_market_snapshot(ticker, bench=bench))
        except Exception as exc:
            errors[ticker] = str(exc)[:180]
    regime = None
    if payload.get("include_regime", True):
        try:
            regime = refresh_market_regime_daily(payload)
        except Exception as exc:
            errors["market_regime_daily"] = str(exc)[:180]
    return {"checked": len(candidates), "missing": len(tickers), "repaired": len(repaired), "errors": errors, "regime_updated": bool(regime)}


def drain_notification_outbox(limit: int = 10) -> dict:
    """Deliver prebuilt messages only when the provider is explicitly enabled."""
    config = email_delivery.config_from_env()
    if not config.ready:
        return {"enabled": False, "claimed": 0, "sent": 0, "failed": 0}
    rows = backend.claim_notifications(limit=limit, max_attempts=3)
    sent = 0
    failed = 0
    for row in rows:
        try:
            if "unsubscribe" not in str(row.get("html") or "").lower():
                raise email_delivery.DeliveryError("Message has no unsubscribe control.")
            provider_id = email_delivery.send_email(
                recipient=row["recipient"],
                subject=row["subject"],
                html=row["html"],
                config=config,
                text=row.get("text_body"),
                idempotency_key=f"notification-{row['id']}",
            )
            backend.complete_notification(row["id"], provider_id)
            sent += 1
        except Exception as exc:
            retry = int(row.get("attempts") or 1) < 3
            backend.fail_notification(row["id"], str(exc), retry=retry)
            failed += 1
    return {"enabled": True, "claimed": len(rows), "sent": sent, "failed": failed}


def queue_daily_user_digests(*, now: datetime | None = None) -> dict:
    """Build one privacy-scoped digest per opted-in user after the ET send hour."""
    config = email_delivery.config_from_env()
    base_url = os.environ.get("APP_BASE_URL", "").strip().rstrip("/")
    secret = os.environ.get("UNSUBSCRIBE_SECRET", "").strip()
    if not config.ready or not base_url or not secret:
        return {"enabled": False, "users": 0, "queued": 0, "empty": 0}
    current = now or datetime.now(timezone.utc)
    eastern = current.astimezone(ZoneInfo("America/New_York"))
    send_hour = max(0, min(23, int(os.environ.get("DIGEST_SEND_HOUR_ET", "17") or 17)))
    if eastern.hour < send_hour:
        return {"enabled": True, "users": 0, "queued": 0, "empty": 0, "waiting": True}

    review = backend.read_engine_review_status() or {}
    logic_alerts = review.get("alerting") or []
    users = backend.notification_users()
    queued = 0
    empty = 0
    needs_collection = {}
    for user in users:
        user_id = str(user.get("user_id") or "")
        state = user.get("state") if isinstance(user.get("state"), dict) else {}
        preferences = state.get("notification_preferences") or {}
        recipient = str(preferences.get("email") or "").strip().lower()
        tickers = [str(t).upper().strip() for t in state.get("watchlist", []) if str(t or "").strip()]
        holdings = (state.get("holdings") or {}).keys() if isinstance(state.get("holdings"), dict) else []
        rules = backend.read_json_table_many("rule_outputs", tickers)
        markets = backend.read_json_table_many("market_snapshots", tickers)
        needs_collection.update(canonical_alerts.needs_collection(tickers, rules=rules, markets=markets))
        events = canonical_alerts.events(
            tickers,
            rules=rules,
            markets=markets,
            holdings=holdings,
            now=current,
            logic_alerts=logic_alerts,
        )
        digest = notification_engine.build_digest(user_id, events, day=eastern.date())
        if not digest["should_send"]:
            empty += 1
            continue
        token = unsubscribe.create_token(user_id, recipient, secret)
        unsubscribe_url = f"{base_url}/email-preferences?token={urllib.parse.quote(token)}"
        message_html = notification_engine.render_digest_html(events, unsubscribe_url=unsubscribe_url)
        inserted = backend.enqueue_notification(
            user_id=user_id,
            digest_key=digest["digest_key"],
            recipient=recipient,
            subject=f"Trading Desk: {digest['count']} item{'s' if digest['count'] != 1 else ''} need attention",
            html=message_html,
        )
        queued += 1 if inserted else 0
    if needs_collection:
        print(f"notification digest: {len(needs_collection)} saved ticker(s) lack observation times: "
              + ", ".join(sorted(needs_collection)))
    return {"enabled": True, "users": len(users), "queued": queued, "empty": empty,
            "needs_collection": needs_collection}


def queue_market_briefings(snapshot: dict, *, now: datetime | None = None, catchup: bool = False) -> dict:
    """Freeze the just-completed canonical snapshot into one morning email/user."""
    current = now or datetime.now(timezone.utc)
    if not (market_briefing.catchup_due(current) if catchup else market_briefing.briefing_due(current)):
        return {"queued": 0, "waiting": True}
    config = email_delivery.config_from_env()
    base_url = os.environ.get("APP_BASE_URL", "").strip().rstrip("/")
    secret = os.environ.get("UNSUBSCRIBE_SECRET", "").strip()
    enabled = os.environ.get("MARKET_BRIEFING_ENABLED", "").lower() == "true"
    if not enabled or not config.ready or not base_url or not secret:
        raise RuntimeError("Market briefing delivery is not configured; legacy cutover is not ready.")
    market_briefing.validate_for_delivery(snapshot, current)
    users = backend.notification_users(channel="market_briefing")
    day = current.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    expires = current.astimezone(ZoneInfo("America/New_York")).replace(hour=10, minute=30, second=0, microsecond=0)
    if catchup:
        end = current.astimezone(ZoneInfo("America/New_York")).replace(hour=16,minute=30,second=0,microsecond=0)
        expires = min(current.astimezone(ZoneInfo("America/New_York")) + timedelta(minutes=15),end)
        snapshot = dict(snapshot,delivery_notice='Delayed delivery. Market data refreshed at ' +
            datetime.fromisoformat(snapshot['generated_at'].replace('Z','+00:00')).astimezone(ZoneInfo('America/New_York')).strftime('%I:%M %p %Z') + '.')
    queued = 0
    for user in users:
        prefs = (user.get("state") or {}).get("notification_preferences") or {}
        recipient = str(prefs.get("email") or "").strip().lower()
        user_id = user["user_id"]
        token = unsubscribe.create_token(user_id, recipient, secret)
        message = market_briefing.render(snapshot, app_url=base_url,
            unsubscribe_url=f"{base_url}/email-preferences?token={urllib.parse.quote(token)}")
        inserted = backend.enqueue_notification(user_id=user_id,
            digest_key=market_briefing.delivery_key(recipient, day), recipient=recipient,
            subject=message["subject"], html=message["html"], text_body=message["text"],
            expires_at=expires.isoformat())
        queued += int(bool(inserted))
    return {"queued": queued, "subscribers": len(users), "snapshot_id": snapshot.get("snapshot_id")}


def _gha_warning(message: str) -> None:
    """Emit a GitHub Actions warning without turning the run red."""
    clean = str(message or "").replace("\n", " ")[:900]
    print(f"::warning::{clean}")


def _download_history(ticker: str):
    return yf.download(ticker, period="2y", interval="1d", auto_adjust=True, progress=False, threads=False, timeout=10)


def _download_benchmark():
    bench = yf.download("SPY", period="2y", interval="1d", auto_adjust=True, progress=False, threads=False, timeout=10)
    if bench is not None:
        bench.attrs["retrieved_at"] = datetime.now(timezone.utc).isoformat()
    return bench


def _flatten_yfinance(hist, ticker: str):
    if hist is None or hist.empty:
        return hist
    if hasattr(hist.columns, "nlevels") and hist.columns.nlevels > 1:
        # yfinance may return either field->ticker or ticker->field. Support both.
        if ticker in hist.columns.get_level_values(0):
            hist = hist[ticker]
        elif ticker in hist.columns.get_level_values(-1):
            hist = hist.xs(ticker, axis=1, level=-1)
    return hist.dropna()


def _market_payload(ticker: str, hist, t_state: dict, retrieved_at: str | None = None):
    close = hist["Close"]
    last = float(close.iloc[-1])
    prev = float(close.iloc[-2]) if len(close) > 1 else last
    change_pct = ((last / prev) - 1) * 100 if prev else 0.0
    retrieved_at = retrieved_at or datetime.now(timezone.utc).isoformat()
    return {
        "ticker": ticker,
        "price": last,
        "change_pct": change_pct,
        "high_52w": t_state.get("high_52w"),
        "low_52w": t_state.get("low_52w"),
        "pct_of_52w_range": t_state.get("pct_of_52w_range"),
        "volume_ratio": t_state.get("vol_ratio"),
        "ma20": t_state.get("ma20"),
        "ma50": t_state.get("ma50"),
        "ma100": t_state.get("ma100"),
        "ma200": t_state.get("ma200"),
        "rs": t_state.get("rs"),
        "rsi14": t_state.get("rsi14"),
        "updated_at": retrieved_at,
        "source_bar": {"date": _bar_date(close.index[-1]), "retrieved_at": retrieved_at},
    }


def _bar_date(label):
    """Keep a daily bar's own session label; never substitute the capture time."""
    if not isinstance(label, date) or label != label:
        return None
    return (label.date() if isinstance(label, datetime) else label).isoformat()


RULE_AUTOLOG_VERSION = 1
RULE_AUTOLOG_ACTIONS = {"enter_now", "watch", "hold_off", "avoid", "accumulate"}
RULE_ACTION_LABELS = {
    "enter_now": ("🚀", "Enter"),
    "watch": ("👀", "Watch"),
    "hold_off": ("🤔", "Hold off"),
    "avoid": ("⛔", "Avoid"),
    "accumulate": ("🌱", "Accumulate"),
}


def _num_or_none(value):
    try:
        if value is None:
            return None
        value = float(value)
        if value != value:
            return None
        return value
    except Exception:
        return None


def _normalize_action_key(raw):
    value = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "enter": "enter_now",
        "buy": "enter_now",
        "enter_long": "enter_now",
        "holdoff": "hold_off",
        "hold": "hold_off",
    }
    return aliases.get(value, value)


def _rule_log_price_key(value):
    num = _num_or_none(value)
    if num is None:
        return "na"
    return f"{num:.2f}"


def _rule_log_signature(t_state: dict) -> str:
    trigger = t_state.get("trigger") if isinstance(t_state.get("trigger"), dict) else {}
    levels = trigger.get("levels") if isinstance(trigger.get("levels"), dict) else {}
    pieces = [
        _normalize_action_key(t_state.get("action")) or "",
        str(t_state.get("state") or ""),
        str(trigger.get("kind") or ""),
        _rule_log_price_key(levels.get("buy_above") or t_state.get("entry")),
        _rule_log_price_key(levels.get("abort_below") or t_state.get("stop")),
        _rule_log_price_key(t_state.get("t1")),
    ]
    return "|".join(pieces)


def _rule_log_level_snapshot(t_state: dict) -> dict:
    trigger = t_state.get("trigger") if isinstance(t_state.get("trigger"), dict) else {}
    levels = trigger.get("levels") if isinstance(trigger.get("levels"), dict) else {}
    out = {
        "entry_price": _num_or_none(t_state.get("entry")),
        "stop_price": _num_or_none(t_state.get("stop")),
        "target1_price": _num_or_none(t_state.get("t1")),
        "target2_price": _num_or_none(t_state.get("t2")),
        "trigger_price": _num_or_none(levels.get("buy_above")),
        "invalidation_price": _num_or_none(levels.get("abort_below")),
    }
    return {
        key: round(value, 2) if value is not None else None
        for key, value in out.items()
    }


def _trigger_summary(t_state: dict) -> str:
    trigger = t_state.get("trigger") if isinstance(t_state.get("trigger"), dict) else {}
    summary = trigger.get("detail") or trigger.get("summary") or t_state.get("trigger_summary")
    if summary:
        return str(summary)
    action = _normalize_action_key(t_state.get("action"))
    price = _num_or_none(t_state.get("price") or t_state.get("last"))
    entry = _num_or_none(t_state.get("entry"))
    if action == "enter_now" and price is not None:
        return f"Enter long at market — ${price:,.2f}."
    if entry is not None:
        return f"Watch trigger near ${entry:,.2f}."
    return "Rules action recorded from scheduled market scan."


def _shadow_evaluations(t_state: dict) -> list[dict]:
    """Record candidate behavior without allowing it to replace the live action."""
    if missing_history.is_insufficient(t_state):
        return []
    return engine_candidates.shadow_evaluations(t_state)


def auto_log_rule_decision(ticker: str, t_state: dict, *, source: str = "worker") -> bool:
    """Persist one rules decision when the worker computes a fresh rules state."""
    tkr = str(ticker or "").upper().strip()
    if not tkr or not isinstance(t_state, dict):
        return False
    action = _normalize_action_key(t_state.get("action"))
    if action not in RULE_AUTOLOG_ACTIONS:
        return False
    price = _num_or_none(t_state.get("price") or t_state.get("last"))
    if price is None:
        return False
    provenance = engine_evaluation.engine_provenance("worker")
    event = t_state.get("entry_event") or {}
    experiment = t_state.get("entry_experiment") or {}
    event_stage = [event.get("event_id"), event.get("status"),
                   bool(event.get("confirmed_session") and event.get("held_closes", 0) >= 2),
                   experiment.get("experiment_id"), experiment.get("eligible")]
    signature = (_rule_log_signature(t_state) + "|" + provenance["rule_code_fingerprint"]
                 + "|event:" + hashlib.sha256(json.dumps(event_stage).encode()).hexdigest()[:12])
    if backend.recent_auto_rule_decision_exists(tkr, signature, within_days=7):
        return False

    today_key = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    signature_hash = hashlib.sha1(signature.encode("utf-8")).hexdigest()[:10]
    emoji, label = RULE_ACTION_LABELS.get(action, ("", action.replace("_", " ").title()))
    trigger = t_state.get("trigger") if isinstance(t_state.get("trigger"), dict) else {}
    receipt = decision_contract.build_decision_receipt(
        tkr,
        {
            **t_state,
            "trigger_summary": _trigger_summary(t_state),
            "data_trust": data_trust.assess_decision_data(t_state),
        },
        engine_version=RULE_ENGINE_VERSION,
    )
    entry = {
        "id": f"rules-auto-{tkr}-{today_key}-{action}-{signature_hash}",
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ticker": tkr,
        "price": round(price, 2),
        "rule_action": action,
        "rule_state": t_state.get("state"),
        "rule_signature": signature,
        "rule_source": source,
        "rule_autolog_version": RULE_AUTOLOG_VERSION,
        "rule_trace": t_state.get("_rule_trace") or [],
        "setup_score": t_state.get("setup_score"),
        "reward_risk": t_state.get("reward_risk"),
        "rs": t_state.get("rs"),
        "vol_ratio": t_state.get("vol_ratio"),
        "trigger_kind": trigger.get("kind"),
        "trigger_summary": _trigger_summary(t_state),
        "trigger_status": trigger.get("status"),
        "entry_is_projected": bool(t_state.get("entry_is_projected")),
        "auto_logged": True,
        "source": "rules_engine",
        "source_label": f"{emoji} {label}",
        "rule_engine_version": RULE_ENGINE_VERSION,
        "decision_receipt": receipt,
        **provenance,
        "decision_attribution": decision_contract.build_rule_attribution(t_state),
        "decision_inputs": decision_contract.build_input_snapshot(t_state, captured_at=receipt["captured_at"]),
        "decision_invariant_issues": decision_contract.decision_invariant_issues(t_state),
        "decision_context": {
            "market_regime": t_state.get("market_regime"),
            "tape_class": t_state.get("state"),
            "extension_warning": bool(t_state.get("extension_warning")),
            "extension_warning_severity": (t_state.get("extension_warning") or {}).get("severity") if isinstance(t_state.get("extension_warning"), dict) else None,
        },
        "shadow_evaluations": _shadow_evaluations(t_state),
        "outcome": None,
        **_rule_log_level_snapshot(t_state),
    }
    backend.upsert_decision_log(entry)
    return True


def _api_key() -> str:
    """Read Claude API key from the canonical name plus legacy aliases."""
    aliases = ("ANTHROPIC_API_KEY", "NTHROPIC_API_KEY", "CLAUDE_API_KEY")
    for name in aliases:
        key = os.environ.get(name, "").strip()
        if key:
            return key
    try:
        import streamlit as st  # type: ignore

        for name in aliases:
            key = str(st.secrets.get(name, "")).strip()
            if key:
                return key
    except Exception:
        pass
    return ""


def _quote_meta(ticker: str) -> dict:
    try:
        info = yf.Ticker(ticker).get_info() or {}
    except Exception:
        info = {}
    earnings_timestamp = info.get("earningsTimestamp") or info.get("earningsTimestampStart")
    try:
        earnings_date = datetime.fromtimestamp(float(earnings_timestamp), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        earnings_date = None
    earnings_days = None
    if earnings_date:
        try:
            earnings_days = (datetime.fromisoformat(earnings_date).date() - datetime.now(timezone.utc).date()).days
        except (TypeError, ValueError):
            earnings_days = None
    if earnings_days is not None and earnings_days < 0:
        earnings_date = None
        earnings_days = None
    quote_type = str(info.get("quoteType") or "").lower() or None
    has_analyst_data = any(info.get(key) is not None for key in (
        "recommendationKey", "targetMeanPrice", "numberOfAnalystOpinions",
    ))
    return {
        "company_name": info.get("shortName") or info.get("longName") or ticker,
        "long_business_summary": info.get("longBusinessSummary"),
        "quote_type": quote_type,
        "asset_category": "crypto" if quote_type == "cryptocurrency" or ticker.endswith("-USD") else "equity",
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "market_cap": info.get("marketCap"),
        "short_pct_float": info.get("shortPercentOfFloat"),
        "institutional_ownership_pct": info.get("heldPercentInstitutions"),
        "dividend_yield": info.get("dividendYield"),
        "earnings_date": earnings_date,
        "earnings_days": earnings_days,
        "expected_eps": info.get("epsForward") or info.get("epsCurrentYear"),
        "forward_pe": info.get("forwardPE"),
        "peg": info.get("pegRatio"),
        "ev_ebitda": info.get("enterpriseToEbitda"),
        "earnings_growth": info.get("earningsGrowth"),
        "revenue_growth": info.get("revenueGrowth"),
        "debt_to_equity": info.get("debtToEquity"),
        "analyst_rec": info.get("recommendationKey"),
        "analyst_target": info.get("targetMeanPrice"),
        "analyst_n": info.get("numberOfAnalystOpinions"),
        "analyst_data_as_of": datetime.now(timezone.utc).isoformat() if has_analyst_data else None,
        "trailing_pe": info.get("trailingPE"),
    }


def _enrich_market_identity(ticker: str, market_payload: dict) -> tuple[dict, dict]:
    """Attach durable company identity without erasing previously verified fields.

    Price downloads and quote metadata are separate Yahoo calls.  The scheduled
    market refresh previously saved only the price payload, which meant Lovable
    received complete identity data only after a full research job happened to
    run.  Preserve an existing profile when a metadata request is temporarily
    sparse and fill it with any newly returned values.
    """
    existing_rows = backend.read_json_table("market_snapshots", ticker)
    existing = existing_rows.get(ticker) if isinstance(existing_rows, dict) else {}
    existing = existing if isinstance(existing, dict) else {}
    existing_profile = existing.get("security_profile")
    existing_profile = existing_profile if isinstance(existing_profile, dict) else {}
    fresh = _quote_meta(ticker)
    fresh = fresh if isinstance(fresh, dict) else {}

    profile = dict(existing_profile)
    for key, value in fresh.items():
        if value not in (None, "", [], {}):
            # A bare ticker is the metadata failure fallback, not a better name.
            if key == "company_name" and str(value).upper() == ticker and profile.get(key):
                continue
            profile[key] = value
    # A cached provider date must never masquerade as the next earnings event.
    # Providers sometimes leave the just-reported quarter in quote metadata.
    earnings_date = profile.get("earnings_date")
    earnings_days = profile.get("earnings_days")
    try:
        parsed_earnings = datetime.fromisoformat(str(earnings_date).replace("Z", "+00:00")) if earnings_date else None
        if parsed_earnings is not None and parsed_earnings.tzinfo is None:
            parsed_earnings = parsed_earnings.replace(tzinfo=timezone.utc)
        computed_days = (
            parsed_earnings.astimezone(timezone.utc).date() - datetime.now(timezone.utc).date()
        ).days if parsed_earnings is not None else None
    except (TypeError, ValueError):
        computed_days = None
    try:
        supplied_days = int(earnings_days) if earnings_days is not None else None
    except (TypeError, ValueError):
        supplied_days = None
    if (earnings_date and computed_days is None) or (computed_days is not None and computed_days < 0) or (supplied_days is not None and supplied_days < 0):
        profile["earnings_date"] = None
        profile["earnings_days"] = None
        profile["earnings_status"] = "unconfirmed"
        profile["earnings_verified"] = False
    company_name = profile.get("company_name") or existing.get("company_name")
    if company_name:
        market_payload["company_name"] = company_name
        profile["company_name"] = company_name
    profile["updated_at"] = market_payload.get("updated_at")
    market_payload["security_profile"] = profile
    return market_payload, profile



def _capture_entry_event(ticker, hist, bench):
    """Shadow only; persist prior-date completed-session origins, never move live action."""
    journal = research_event_store.capture(backend, ticker=ticker, history=hist, benchmark=bench,
        compute=lambda stock, benchmark: tactical.apply_extension_execution_overlay(
            tactical.compute(stock, benchmark) or {}),
        fingerprint=engine_evaluation.engine_provenance("worker")["rule_code_fingerprint"],
        completed_before=datetime.now(ZoneInfo("America/New_York")).date())
    root = Path(__file__).resolve().parent
    spec = research_protocol.active_registration(root)
    sources = {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
               for name in spec.get("source_hashes", {})}
    status = research_protocol.registration_status(spec, source_hashes=sources, ticker=ticker,
                session=(journal.get("event") or {}).get("fired_session") or "0001-01-01")
    return (journal.get("event") or {"status": "unavailable",
            "reason": journal.get("reason", "No observed crossing yet.")}), status


def _benchmark_bar(bench) -> dict:
    return {"date": _bar_date(bench.index[-1]),
            "retrieved_at": bench.attrs.get("retrieved_at") or datetime.now(timezone.utc).isoformat()}


def _served_decision_receipt(ticker: str, rule_payload: dict, source_bar: dict | None = None,
                             benchmark_bar: dict | None = None) -> dict:
    """Build the receipt the API serves, with data trust and changes since the last one."""
    try:
        prior = (backend.read_json_table("rule_outputs", ticker) or {}).get(ticker) or {}
    except Exception:
        prior = {}
    previous = prior.get("decision_receipt") if isinstance(prior, dict) else None
    source_bar = dict(source_bar or {"date": None, "retrieved_at": None})
    benchmark_bar = dict(benchmark_bar or {"date": None, "retrieved_at": None})
    trust = canonical_alerts.block_stale_sources(
        data_trust.assess_decision_data(rule_payload), ticker, source_bar, benchmark_bar,
        now=datetime.now(timezone.utc))
    receipt = decision_contract.build_decision_receipt(
        ticker,
        {**rule_payload, "trigger_summary": _trigger_summary(rule_payload), "data_trust": trust},
        engine_version=RULE_ENGINE_VERSION,
        previous=previous if isinstance(previous, dict) else None,
    )
    receipt["source_bar"] = source_bar
    receipt["benchmark_source_bar"] = benchmark_bar
    return missing_history.attach(receipt, rule_payload)


def refresh_market_snapshot(ticker: str, bench=None) -> dict:
    ticker = str(ticker or "").upper().strip()
    if not ticker:
        raise ValueError("ticker is required")
    hist = _flatten_yfinance(_download_history(ticker), ticker)
    retrieved_at = datetime.now(timezone.utc).isoformat()
    bench = _flatten_yfinance(bench if bench is not None else _download_benchmark(), "SPY")
    if hist is None or hist.empty or bench is None or bench.empty:
        raise RuntimeError(f"No market history returned for {ticker}")
    t_state = missing_history.compute(hist, bench)
    if not t_state:
        raise RuntimeError(f"Rule engine could not compute {ticker}")
    t_state = missing_history.enforce(tactical.apply_extension_execution_overlay(t_state) or t_state)
    market_payload = _market_payload(ticker, hist, t_state, retrieved_at)
    market_payload, _ = _enrich_market_identity(ticker, market_payload)
    t_state["price"] = market_payload.get("price", t_state.get("price"))
    rule_payload = dict(t_state)
    insufficient = missing_history.is_insufficient(rule_payload)
    if not insufficient:
        rule_payload["entry_event"], rule_payload["entry_experiment"] = _capture_entry_event(ticker, hist, bench)
    trigger = rule_payload.get("trigger") or {}
    if isinstance(trigger, dict) and not insufficient:
        rule_payload["trigger_summary"] = trigger.get("summary")
    receipt = _served_decision_receipt(ticker, rule_payload, market_payload.get("source_bar"),
                                     _benchmark_bar(bench))
    consistency = decision_contract.receipt_consistency(ticker, {
        "receipt": receipt,
        "rule_output": {**rule_payload, "rule_engine_version": RULE_ENGINE_VERSION},
    })
    rule_payload["decision_receipt"] = receipt
    rule_payload["decision_attribution"] = (receipt["attribution"] if insufficient
                                            else decision_contract.build_rule_attribution(rule_payload))
    rule_payload["decision_consistency"] = {"ok": not consistency, "mismatches": consistency}
    rule_payload["shadow_evaluations"] = _shadow_evaluations(rule_payload)
    backend.upsert_json_table("market_snapshots", "ticker", ticker, market_payload, source="yahoo")
    backend.upsert_json_table("rule_outputs", "ticker", ticker, rule_payload, source="rules")
    logged = (not canonical_alerts.sources_blocked(receipt.get("data_trust"))
              and auto_log_rule_decision(ticker, rule_payload, source="worker_market_scan"))
    return {
        "ticker": ticker,
        "price": market_payload.get("price"),
        "action": rule_payload.get("action"),
        "auto_logged": logged,
        "updated_at": market_payload.get("updated_at"),
    }


def _fresh_tactical_state(ticker: str) -> tuple[dict, dict]:
    """Recompute the rule state so PM work is tied to current market data."""
    ticker = str(ticker or "").upper().strip()
    hist = _flatten_yfinance(_download_history(ticker), ticker)
    retrieved_at = datetime.now(timezone.utc).isoformat()
    bench = _flatten_yfinance(_download_benchmark(), "SPY")
    if hist is None or hist.empty or bench is None or bench.empty:
        raise RuntimeError(f"No market history returned for {ticker}")
    t_state = missing_history.compute(hist, bench) or {}
    if not t_state:
        raise RuntimeError(f"Rule engine could not compute {ticker}")
    t_state = missing_history.enforce(tactical.apply_extension_execution_overlay(t_state) or t_state)
    market_payload = _market_payload(ticker, hist, t_state, retrieved_at)
    market_payload, meta = _enrich_market_identity(ticker, market_payload)
    t_state["price"] = market_payload.get("price", t_state.get("price"))
    rule_payload = dict(t_state)
    insufficient = missing_history.is_insufficient(rule_payload)
    if not insufficient:
        rule_payload["entry_event"], rule_payload["entry_experiment"] = _capture_entry_event(ticker, hist, bench)
    trigger = rule_payload.get("trigger") or {}
    if isinstance(trigger, dict) and not insufficient:
        rule_payload["trigger_summary"] = trigger.get("summary")
    receipt = _served_decision_receipt(ticker, rule_payload, market_payload.get("source_bar"),
                                     _benchmark_bar(bench))
    consistency = decision_contract.receipt_consistency(ticker, {
        "receipt": receipt,
        "rule_output": {**rule_payload, "rule_engine_version": RULE_ENGINE_VERSION},
    })
    rule_payload["decision_receipt"] = receipt
    rule_payload["decision_attribution"] = (receipt["attribution"] if insufficient
                                            else decision_contract.build_rule_attribution(rule_payload))
    rule_payload["decision_consistency"] = {"ok": not consistency, "mismatches": consistency}
    rule_payload["shadow_evaluations"] = _shadow_evaluations(rule_payload)
    backend.upsert_json_table("market_snapshots", "ticker", ticker, market_payload, source="yahoo")
    backend.upsert_json_table("rule_outputs", "ticker", ticker, rule_payload, source="rules")
    return rule_payload, meta


def refresh_full_report(ticker: str) -> dict:
    from research_reliability import ResearchFailure
    ticker = str(ticker or "").upper().strip()
    api_key = _api_key()
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY is not configured for the worker")
    budget = backend.reserve_research_generation(ticker)
    if not budget["allowed"]:
        return {"skipped": True, "reason": budget["reason"], "ticker": ticker}
    t_state, meta = _fresh_tactical_state(ticker)
    if t_state.get("action") == "insufficient_history":
        return {"skipped": True, "reason": "insufficient_history", "ticker": ticker}
    company_name = meta.get("company_name") or ticker
    pm = get_pm_view(ticker, t_state, api_key=api_key, company_name=company_name)
    dossier = get_decision_dossier(
        ticker,
        t_state,
        modifiers=[],
        meta=meta,
        pm_data=pm,
        api_key=api_key,
        company_name=company_name,
        # Background jobs need a dependable, bounded response more than the
        # oversized legacy dossier.  The fast contract still returns every
        # public research field while avoiding frequent 45-second timeouts.
        fast=True,
    )
    # Graceful UI fallbacks are not successful background research jobs. Keep
    # the previous report intact and let the queue record a retryable failure.
    dossier = dossier if isinstance(dossier, dict) else {}
    if "claude" not in str(dossier.get("_source") or "").lower() or _dossier_contract_issues(dossier):
        raise ResearchFailure(dossier.get("_source"), _dossier_contract_issues(dossier))
    generated_at = datetime.now(timezone.utc).isoformat()
    pm_payload = {
        **(pm or {}),
        "_worker_generated_at": generated_at,
        "_market_price": t_state.get("price"),
    }
    payload = {
        "pm": pm_payload,
        "dossier": dossier or {},
        "meta": meta,
        "_worker_generated_at": generated_at,
        "_market_price": t_state.get("price"),
        "_rule_action": t_state.get("action"),
        "_earnings_date": meta.get("earnings_date"),
        "_fundamentals_fingerprint": _fundamentals_fingerprint(meta),
    }
    backend.upsert_json_table("research_reports", "ticker", ticker, payload, source=(dossier or {}).get("_source") or "claude")
    return {
        "ticker": ticker,
        "report_source": (dossier or {}).get("_source"),
        "updated_at": payload.get("_worker_generated_at"),
    }


def refresh_watchlist_market_scan(payload: dict | None = None) -> dict:
    payload = payload or {}
    tickers = payload.get("tickers") or []
    clean = [str(t or "").upper().strip() for t in tickers]
    clean = [t for t in dict.fromkeys(clean) if t]
    if not clean:
        return {"updated": 0, "errors": {"watchlist": "No tickers supplied"}}
    backend.sync_watchlist_assets(clean)
    updated = []
    errors = {}
    bench = _flatten_yfinance(_download_benchmark(), "SPY")
    if bench is None or bench.empty:
        raise RuntimeError("No benchmark history returned for SPY")
    max_workers = min(8, max(1, len(clean)))
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(refresh_market_snapshot, ticker, bench): ticker for ticker in clean}
        for future in as_completed(futures):
            ticker = futures[future]
            try:
                updated.append(future.result())
            except Exception as exc:
                errors[ticker] = str(exc)[:240]
    return {"updated": len(updated), "errors": errors, "tickers": [r["ticker"] for r in updated]}


def queue_stale_watchlist_market_scan(max_age_minutes: int = 10, limit: int = 100) -> dict:
    """Queue a watchlist scan when scheduled worker runs find stale rows."""
    tickers = backend.stale_watchlist_market_tickers(
        max_age_minutes=max_age_minutes,
        limit=limit,
    )
    tickers = [ticker for ticker in tickers if market_freshness.worker_should_refresh(ticker)]
    failure_counts = {}
    hard_unavailable = set()
    now = datetime.now(timezone.utc)
    for job in backend.latest_jobs(limit=100, summary=True):
        stamp = job.get("completed_at") or job.get("updated_at") or job.get("created_at")
        try:
            if isinstance(stamp, str):
                stamp = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            if (now - stamp).total_seconds() > 24 * 60 * 60:
                continue
        except (TypeError, ValueError, AttributeError):
            continue
        failed_tickers = []
        result = job.get("result") if isinstance(job.get("result"), dict) else {}
        errors = result.get("errors") if isinstance(result.get("errors"), dict) else {}
        if job.get("job_type") == "watchlist_market_scan":
            failed_tickers.extend(errors)
            for ticker, detail in errors.items():
                message = str(detail or "").lower()
                if any(token in message for token in ("quote not found", "may be delisted", "no data found")):
                    hard_unavailable.add(str(ticker or "").upper().strip())
        if job.get("job_type") == "market_snapshot" and job.get("status") == "failed":
            failed_tickers.append(job.get("ticker"))
        for ticker in failed_tickers:
            clean = str(ticker or "").upper().strip()
            if clean:
                failure_counts[clean] = failure_counts.get(clean, 0) + 1
    cooldown_tickers = sorted(
        ticker for ticker in tickers
        if ticker in hard_unavailable or failure_counts.get(ticker, 0) >= 3
    )
    tickers = [ticker for ticker in tickers if ticker not in cooldown_tickers]
    if not tickers:
        return {
            "queued": False,
            "tickers": [],
            "cooldown_tickers": cooldown_tickers,
            "reason": "snapshots current for the active or last completed market session",
        }
    job_id = backend.enqueue_job(
        "watchlist_market_scan",
        payload={
            "tickers": tickers,
            "source": "scheduled_maintenance",
            "max_age_minutes": max_age_minutes,
        },
        priority=30,
        requested_by="worker-maintenance",
    )
    return {
        "queued": True,
        "job_id": job_id,
        "tickers": tickers,
        "cooldown_tickers": cooldown_tickers,
    }


def _fundamentals_fingerprint(profile: dict | None) -> str | None:
    profile = profile if isinstance(profile, dict) else {}
    # Market cap, forward P/E and PEG move with the share price. Including
    # them turned ordinary quote refreshes into paid research refreshes.
    keys = ("debt_to_equity", "earnings_growth", "revenue_growth")
    values = {key: profile.get(key) for key in keys}
    if not any(value is not None for value in values.values()):
        return None
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()[:16]


def queue_stale_research_refresh(max_age_days: int = 7, limit: int = 3) -> dict:
    """Queue bounded report refreshes for missing or stale watchlist research."""
    from research_reliability import retry_window
    if not _api_key():
        return {
            "queued": False,
            "tickers": [],
            "reason": "Claude API key is not configured",
        }

    tickers = backend.enabled_watchlist_tickers(limit=250)
    retry_states = backend.research_retry_states(tickers)
    retry_states = retry_states if isinstance(retry_states, dict) else {}
    now = datetime.now(timezone.utc)
    provider_pause = retry_window(retry_states.pop("__provider__", {}), now)
    if provider_pause.get("cooling_down"):
        return {"queued": False, "tickers": [], "reason": "Provider quota/authentication pause; automatic research retries suspended",
                "provider_error_code": provider_pause.get("error_code"),
                "provider_retry_after": provider_pause.get("retry_after")}
    budget = backend.reserve_research_generation()
    if budget["remaining"] <= 0:
        return {"queued": False, "tickers": [], "reason": "Daily research report limit reached"}
    budget_cooldown = set(budget["cooldown_tickers"])
    reports = backend.read_json_table_many("research_reports", tickers, maintenance=True)
    markets = backend.read_json_table_many("market_snapshots", tickers, maintenance=True)
    rules = backend.read_json_table_many("rule_outputs", tickers, maintenance=True)
    now = datetime.now(timezone.utc)
    threshold_minutes = max(1, int(max_age_days)) * 1440
    candidates = []
    for ticker in tickers:
        report = reports.get(ticker) or {}
        stamp = (
            report.get("_worker_generated_at")
            or report.get("generated_at")
        )
        try:
            parsed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            age_minutes = max(0.0, (now - parsed).total_seconds() / 60.0)
        except (TypeError, ValueError):
            age_minutes = None
        market = markets.get(ticker) or {}
        profile = market.get("security_profile") if isinstance(market.get("security_profile"), dict) else {}
        rule = rules.get(ticker) or {}
        current_action = ((rule.get("decision_receipt") or {}).get("action") if isinstance(rule.get("decision_receipt"), dict) else None) or rule.get("action")
        if current_action == "insufficient_history":
            continue
        change_reasons = []
        if report.get("_rule_action") and current_action and str(report.get("_rule_action")).lower() != str(current_action).lower():
            change_reasons.append("decision_changed")
        if report.get("_earnings_date") != profile.get("earnings_date") and (report.get("_earnings_date") or profile.get("earnings_date")):
            change_reasons.append("earnings_changed")
        current_fingerprint = _fundamentals_fingerprint(profile)
        if report.get("_fundamentals_fingerprint") and current_fingerprint and report.get("_fundamentals_fingerprint") != current_fingerprint:
            change_reasons.append("fundamentals_changed")
        try:
            price_move = abs(float(market.get("price") or market.get("last")) / float(report.get("_market_price")) - 1) * 100
            if price_move >= 10:
                change_reasons.append("price_moved")
        except (TypeError, ValueError, ZeroDivisionError):
            pass
        if not report:
            candidates.append((0, ticker, "research_missing", None))
        elif report.get("_maintenance_incomplete") or any(marker in str(report.get("dossier") or report.get("pm") or {}).lower() for marker in ("rules fallback", "claude pm research did not complete", "identity guard rejected")) and not (
            isinstance(report.get("dossier"), dict)
            and "claude" in str(report["dossier"].get("_source") or "").lower()
            and report["dossier"].get("dossier")
        ):
            candidates.append((0, ticker, "research_incomplete", age_minutes))
        elif change_reasons:
            candidates.append((0, ticker, "+".join(change_reasons), age_minutes))
        elif age_minutes is None or age_minutes >= threshold_minutes:
            candidates.append((1, ticker, "research_stale", age_minutes))

    cooldown = {ticker: retry_window(row, now) for ticker, row in retry_states.items()}
    ready = [row for row in sorted(candidates) if row[1] not in budget_cooldown and not cooldown.get(row[1], {}).get("cooling_down")]
    queued = []
    for _, ticker, reason, age_minutes in ready[:min(max(1, int(limit)), budget["remaining"])]:
        job_id = backend.enqueue_job(
            "full_report",
            ticker=ticker,
            payload={
                "source": "scheduled_research_maintenance",
                "reason": reason,
                "age_minutes": round(age_minutes, 1) if age_minutes is not None else None,
                "max_age_days": max(1, int(max_age_days)),
            },
            priority=35,
            requested_by="worker-maintenance",
        )
        if job_id:
            queued.append({"ticker": ticker, "job_id": job_id, "reason": reason})
    return {
        "queued": bool(queued),
        "tickers": [item["ticker"] for item in queued],
        "jobs": queued,
        "candidate_count": len(candidates),
        "cooldown_tickers": sorted(t for t, state in cooldown.items() if state["cooling_down"]),
        "reason": "Scheduled research retries cooling down" if candidates and not ready else None,
    }


def queue_scheduled_backend_maintenance() -> dict:
    """Keep regime intraday-current; run slower repair work once per UTC day."""
    today = date.today()
    now = datetime.now(timezone.utc)
    recent = backend.latest_jobs(limit=100, summary=True)
    saved_regime_rows = backend.read_json_table("market_regime_daily", limit=1)
    saved_regime = next(iter(saved_regime_rows.values()), {}) if saved_regime_rows else {}
    saved_crypto = saved_regime.get("crypto_regime") if isinstance(saved_regime, dict) else {}
    force_crypto_upgrade = not isinstance(saved_crypto, dict) or saved_crypto.get("model_version") != CRYPTO_REGIME_MODEL_VERSION
    force_regime_upgrade = not isinstance(saved_regime, dict) or saved_regime.get("schema_version") != MARKET_REGIME_SCHEMA_VERSION
    regime_stamp = saved_regime.get("generated_at") if isinstance(saved_regime, dict) else None
    try:
        regime_age_minutes = (now - datetime.fromisoformat(str(regime_stamp).replace("Z", "+00:00"))).total_seconds() / 60
    except (TypeError, ValueError):
        regime_age_minutes = float("inf")
    queued = []
    for job_type, priority in (("market_regime_daily", 20), ("repair_missing_data", 40)):
        already_today = False
        for row in recent:
            if row.get("job_type") != job_type or row.get("status") not in {"queued", "running", "succeeded"}:
                continue
            stamp = row.get("created_at")
            stamp_date = stamp.date() if hasattr(stamp, "date") else None
            if stamp_date == today:
                already_today = True
                break
        if job_type == "market_regime_daily" and (force_crypto_upgrade or force_regime_upgrade):
            already_today = False
        elif job_type == "market_regime_daily" and regime_age_minutes >= 90:
            # GitHub runs throughout the day. A once-daily gate left Lovable on
            # an overnight decision while Streamlit used current market data.
            # Refresh the canonical snapshot whenever it is materially stale;
            # the recent-job check above still prevents duplicate active runs.
            recent_regime_job = next((
                row for row in recent
                if row.get("job_type") == "market_regime_daily"
                and row.get("status") in {"queued", "running", "succeeded"}
            ), None)
            recent_stamp = recent_regime_job.get("created_at") if recent_regime_job else None
            try:
                recent_age = (now - recent_stamp).total_seconds() / 60
            except (TypeError, AttributeError):
                recent_age = float("inf")
            already_today = recent_age < 60
        if not already_today:
            job_id = backend.enqueue_job(job_type, priority=priority, requested_by="worker-maintenance")
            if job_id:
                queued.append(job_type)
    return {"queued": queued}


def _backfill_shadow_candidates(entries: list[dict], *, persist=None) -> int:
    """Attach current shadow candidates to historical immutable snapshots.

    Only missing candidate versions are appended. Existing historical shadow
    records are never rewritten, and the production action remains untouched.
    """
    from outcome_store import BACKFILL_VERSION
    persist = persist or backend.upsert_decision_log
    target_candidates = {"entry_timing_guard", "regime_quality_gate", "confirmed_structural_avoid", "confirmed_entry_hold"}
    updated = 0
    for entry in entries or []:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        if not isinstance(entry.get("decision_inputs"), dict):
            # Do not reconstruct old calls from today's data or incomplete
            # legacy rows. Backfill is valid only from frozen decision inputs.
            continue
        state = engine_candidates.decision_state_from_log(entry)
        generated = [
            row for row in engine_candidates.shadow_evaluations(state)
            if row.get("candidate") in target_candidates
        ]
        existing = list(entry.get("shadow_evaluations") or [])
        existing_keys = {
            (str(row.get("candidate")), str(row.get("version")))
            for row in existing if isinstance(row, dict)
        }
        additions = [
            row for row in generated
            if (str(row.get("candidate")), str(row.get("version"))) not in existing_keys
        ]
        if not additions:
            entry["shadow_backfill_version"] = BACKFILL_VERSION
            persist(entry)
            continue
        entry["shadow_evaluations"] = existing + additions
        outcome = entry.get("outcome") if isinstance(entry.get("outcome"), dict) else None
        if outcome and engine_evaluation.number_or_none(outcome.get("forward_return_pct")) is not None:
            outcome["shadow_results"] = engine_evaluation.shadow_outcomes(entry, outcome)
        entry["shadow_backfill_version"] = BACKFILL_VERSION
        persist(entry)
        updated += 1
    return updated


OUTCOME_SCORING_MIN_INTERVAL_HOURS = 20


def _outcome_scoring_recently_ran(min_interval_hours: float) -> dict | None:
    """Return the last engine_review_status payload if it is still fresh, else None.

    Reading it is a single small-row lookup, unlike the unbounded decisions_log
    scan below, so it is safe to do on every worker maintenance pass.
    """
    if min_interval_hours <= 0:
        return None
    try:
        last_status = backend.read_engine_review_status()
    except Exception as exc:
        # A failed checkpoint read must not trigger an expensive history scan.
        # The maintenance caller reports this failure and retries on its next pass.
        raise RuntimeError("Outcome scoring checkpoint unavailable; history scan deferred") from exc
    if not isinstance(last_status, dict):
        return None
    # A partial-error publication is evidence of the completed paths, not a
    # successful maintenance checkpoint. The durable six-hour attempt gate
    # still bounds retries and bandwidth use.
    if (last_status.get('evidence_quality') or {}).get('scoring_error_count', 0):
        return None
    generated_at = last_status.get("generated_at")
    if not generated_at:
        return None
    try:
        last_run = datetime.fromisoformat(str(generated_at).replace("Z", "+00:00"))
        if last_run.tzinfo is None:
            last_run = last_run.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
    age_hours = (datetime.now(timezone.utc) - last_run).total_seconds() / 3600
    return last_status if age_hours < min_interval_hours else None


def score_due_rule_outcomes(
    max_entries: int = 12,
    *,
    min_interval_hours: float = OUTCOME_SCORING_MIN_INTERVAL_HOURS,
    recovery: bool = False,
) -> dict:
    """Score a bounded original-record batch, retaining exact full-history cohorts.

    Cheap daily/cooldown gates precede all history reads. A compact full index
    selects the canonical cohorts; report projections omit bulky frozen inputs.
    Only due/backfill originals are hydrated. The same transfer/run/monthly
    allowances gate every read, and failures preserve the prior publication.
    """
    recent = _outcome_scoring_recently_ran(min_interval_hours)
    if recent is not None:
        return {
            "scored": 0,
            "shadow_backfilled": 0,
            "errors": {},
            "alerts": len(recent.get("alerting") or []),
            "flags": recent.get("flags") or [],
            "remaining_due": recent.get("remaining_due", 0),
            "skipped": "scored_recently",
            "last_scored_at": recent.get("generated_at"),
        }
    claimed = backend.reserve_outcome_scoring_recovery() if recovery else backend.reserve_outcome_scoring_attempt()
    if not claimed:
        return {"scored": 0, "errors": {}, "skipped": "repair_already_attempted" if recovery else "attempt_cooldown"}
    import outcome_store
    store = outcome_store.OutcomeStore()
    # Cohort selection uses the exact original algorithm over compact metadata.
    # Report projections are never treated as original records for scoring/writes.
    saved_entries = store.load()
    cohorts = engine_evaluation.independent_cohorts(saved_entries, spacing_days=7)
    max_entries = min(12, max(1, int(max_entries)))
    today = date.today()
    due = []
    for entry in cohorts:
        try:
            logged = datetime.fromisoformat(str(entry.get("ts")).replace("Z", "+00:00")).date()
        except (TypeError, ValueError):
            continue
        if (today - logged).days < OUTCOME_MIN_AGE_DAYS:
            continue
        outcome = entry.get("outcome") or {}
        if outcome.get("evaluation_complete") and outcome.get("score_version") == OUTCOME_SCORE_VERSION:
            continue
        try:
            scored_today = datetime.fromisoformat(str(outcome.get("ts")).replace("Z", "+00:00")).date() == today
        except (TypeError, ValueError):
            scored_today = False
        if not scored_today:
            due.append(entry)
    total_due = len(due)
    # Finish mature 14-session evidence before repeatedly topping up already
    # scored paths to 30 sessions. The old oldest-first queue delayed the audit
    # of newer rule calls while rescoring the same partial older cohorts daily.
    def score_priority(entry):
        outcome = entry.get("outcome") or {}
        logged = engine_evaluation._entry_date(entry) or today
        needs_primary = (
            outcome.get("evaluation_version") != OUTCOME_SCORE_VERSION
            or outcome.get("forward_return_pct") is None
        )
        priority = 0 if needs_primary and (today - logged).days >= 20 else 2 if needs_primary else 1
        return priority, logged, str(entry.get("id") or "")
    due.sort(key=score_priority)
    due = due[:max_entries]
    shadow_pending = [row for row in cohorts if outcome_store.needs_backfill(row)]
    backfill_ids = [row['id'] for row in shadow_pending[:max_entries]]
    originals = store.full_rows([row['id'] for row in due] + backfill_ids)
    original_backfill = [row for row in originals.values() if outcome_store.needs_backfill(row)]
    backfilled = _backfill_shadow_candidates(original_backfill, persist=store.persist)
    due = [originals[row['id']] for row in due]

    benchmark = None
    if due:
        benchmark = _flatten_yfinance(_download_benchmark(), "SPY")
    updated = 0
    errors = {}
    history_cache = {}
    for entry in due:
        ticker = str(entry.get("ticker") or "").upper().strip()
        if not ticker:
            continue
        try:
            if ticker not in history_cache:
                history_cache[ticker] = _flatten_yfinance(_download_history(ticker), ticker)
            hist = history_cache[ticker]
            if hist is None or hist.empty:
                raise RuntimeError("No market history returned")
            scored = engine_evaluation.score_forward_outcome(
                entry,
                hist,
                benchmark_history=(None if ticker.endswith("-USD") else benchmark),
                as_of=today,
            )
            if not scored:
                continue
            primary = (scored.get("horizons") or {}).get("14") or {}
            if scored.get("rule_family") == "wait":
                note = f"Patience outcome: {str(scored.get('patience_status') or 'waiting').replace('_', ' ')}."
            elif primary:
                note = f"14-session outcome: {primary.get('return_pct', 0):+.1f}%."
            else:
                note = "Evaluation started; the 14-session directional outcome is still pending."
            new_outcome = {
                "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "result": "auto_scored",
                "right_sources": ["rules"] if scored.get("credited") is True else [],
                "result_pct": scored.get("forward_return_pct"),
                "note": note,
                "auto_scored": True,
                "score_version": OUTCOME_SCORE_VERSION,
                **scored,
            }
            store.persist({**entry, "outcome": new_outcome})
            entry["outcome"] = new_outcome
            updated += 1
        except Exception as exc:
            errors[ticker] = str(exc)[:180]

    # Entries are updated in place by backfill/scoring; a second full download
    # duplicates the same evidence and invalidates the process read cache.
    refreshed = [originals.get(row['id'], row) for row in saved_entries]
    evidence = outcome_store.report(refreshed, store.counts, as_of=today)
    evidence['evidence_quality']['shadow_backfill_pending'] = sum(outcome_store.needs_backfill(row) for row in refreshed)
    evidence['evidence_quality']['maintenance_read_bytes'] = store.bytes_read
    evidence['evidence_quality']['scoring_error_count'] = len(errors)
    evidence['evidence_quality']['maintenance_status'] = 'partial_error' if errors else 'batch_complete'
    evidence['evidence_quality']['maintenance_scope'] = 'exact_full_history_cohorts_bounded_original_batch'
    flags = evidence["flags"]
    alerting = [row for row in flags if row.get("status") in {"watch", "review_logic"}]
    status = {
        **engine_evaluation.evidence_payload(evidence, include_cases=True),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "score_version": OUTCOME_SCORE_VERSION,
        "scored_now": updated,
        "remaining_due": max(0, total_due - updated),
        "flags": flags,
        "alerting": alerting,
    }
    backend.write_engine_review_status(status)
    return {
        "scored": updated,
        "shadow_backfilled": backfilled,
        "errors": errors,
        "alerts": len(alerting),
        "flags": flags,
        "remaining_due": status["remaining_due"],
        "maintenance_read_bytes": store.bytes_read,
        "hydrated_original_count": len(originals),
        "cohort_count": len(cohorts),
        "logged_count": store.counts["engine_count"],
    }


def _enrich_idea_candidates(candidates: list[dict], *, refresh: bool = False) -> list[dict]:
    """Attach canonical market/rules data without converting theme fit to action.

    New research candidates often are not on the user's watchlist, so they do
    not necessarily have a saved market snapshot. A generated screen and an
    explicit metrics refresh recompute every candidate through the same market
    and tactical engine used by Analyze before publishing the joined fields.
    """
    clean = []
    for candidate in candidates or []:
        if not isinstance(candidate, dict):
            continue
        ticker = str(candidate.get("ticker") or "").upper().strip()
        if ticker:
            clean.append((ticker, candidate))
    tickers = list(dict.fromkeys(ticker for ticker, _ in clean))
    refresh_errors: dict[str, str] = {}
    if refresh and tickers:
        bench = _flatten_yfinance(_download_benchmark(), "SPY")
        if bench is None or bench.empty:
            refresh_errors = {ticker: "Benchmark data was unavailable." for ticker in tickers}
        else:
            max_workers = min(6, len(tickers))
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {
                    executor.submit(refresh_market_snapshot, ticker, bench): ticker
                    for ticker in tickers
                }
                for future in as_completed(futures):
                    ticker = futures[future]
                    try:
                        future.result()
                    except Exception as exc:
                        refresh_errors[ticker] = str(exc)[:240]
    markets = backend.read_json_table_many("market_snapshots", tickers)
    rules = backend.read_json_table_many("rule_outputs", tickers)
    enriched = []
    for ticker, candidate in clean:
        market = markets.get(ticker) or {}
        rule = rules.get(ticker) or {}
        receipt = rule.get("decision_receipt") if isinstance(rule.get("decision_receipt"), dict) else {}
        profile = market.get("security_profile") if isinstance(market.get("security_profile"), dict) else {}
        trust = receipt.get("data_trust") if isinstance(receipt.get("data_trust"), dict) else {}
        revenue_growth = profile.get("revenue_growth") or market.get("revenue_growth")
        earnings_days = profile.get("earnings_days") or rule.get("earnings_days")
        if not isinstance(earnings_days, (int, float)) or earnings_days < 0:
            earnings_days = None
        enriched.append({
            **candidate,
            "ticker": ticker,
            "_name": market.get("company_name") or profile.get("company_name") or candidate.get("company") or ticker,
            "_price": market.get("price") or market.get("last") or receipt.get("price"),
            "_change": market.get("change_pct"),
            # Canonical, deterministic output; never derived from the theme score.
            "_action": receipt.get("action") or rule.get("action"),
            "_action_confidence": receipt.get("confidence") or rule.get("decision_confidence"),
            "_state": receipt.get("state") or rule.get("state"),
            "_rs": rule.get("rs") or market.get("rs"),
            "_market_cap": profile.get("market_cap") or market.get("market_cap"),
            "_sector": profile.get("sector") or market.get("sector"),
            "_industry": profile.get("industry") or market.get("industry"),
            "_revenue_growth": revenue_growth,
            "_revenue_growth_pct": (
                round(float(revenue_growth) * 100, 2)
                if isinstance(revenue_growth, (int, float)) else None
            ),
            "_debt_equity": profile.get("debt_to_equity") or market.get("debt_to_equity"),
            "_earnings_days": earnings_days,
            "_data_as_of": receipt.get("source_as_of") or market.get("updated_at") or market.get("data_as_of"),
            "_data_freshness": (
                "fresh" if refresh and ticker not in refresh_errors
                else trust.get("freshness") or "unknown"
            ),
            "_metrics_error": refresh_errors.get(ticker),
        })
    return enriched


def _locked_idea_state(cur, user_id: str) -> tuple[dict, list]:
    """Re-read the workspace under a row lock so concurrent edits survive."""
    cur.execute("SELECT 1 FROM user_app_state WHERE user_id = %s::uuid FOR UPDATE", (user_id,))
    state = dict(user_state_store.load(cur, user_id) or {})
    state.pop("_revision", None)
    runs = state.get("idea_discovery_runs") if isinstance(state.get("idea_discovery_runs"), list) else []
    return state, list(runs)


def process_job(job: dict) -> dict:
    job_type = job.get("job_type")
    ticker = job.get("ticker")
    payload = job.get("payload") or {}
    if job_type in LEGACY_IGNORED_JOB_TYPES:
        return {
            "retired": True,
            "message": f"Legacy {job_type} job ignored. PM memos refresh inline from the Analyze page.",
        }
    if job_type == "market_snapshot":
        return refresh_market_snapshot(ticker)
    if job_type == "watchlist_market_scan":
        return refresh_watchlist_market_scan(payload)
    if job_type == "full_report":
        return refresh_full_report(ticker)
    if job_type == "market_regime_daily":
        return refresh_market_regime_daily(payload)
    if job_type == "repair_missing_data":
        return repair_missing_data(payload)
    if job_type == "idea_discovery":
        query = str(payload.get("query") or "").strip()
        user_id = str(payload.get("user_id") or "").strip()
        mode = str(payload.get("mode") or "generate")
        if mode == "metrics_refresh":
            run_id = str(payload.get("run_id") or "")
            with backend.db_connection() as conn:
                with conn.cursor() as cur:
                    state = user_state_store.load(cur, user_id) or {}
            runs = state.get("idea_discovery_runs") if isinstance(state.get("idea_discovery_runs"), list) else []
            target = next((row for row in runs if str(row.get("run_id") or "") == run_id), None)
            if target is None:
                raise ValueError("Saved idea screen was not found.")
            result = target.get("result") if isinstance(target.get("result"), dict) else {}
            candidates = _enrich_idea_candidates(result.get("candidates") or [], refresh=True)
            with backend.db_connection() as conn, conn.transaction():
                with conn.cursor() as cur:
                    state, runs = _locked_idea_state(cur, user_id)
                    target = next((row for row in runs if str(row.get("run_id") or "") == run_id), None)
                    if target is None:
                        raise ValueError("Saved idea screen was not found.")
                    result = dict(target.get("result") if isinstance(target.get("result"), dict) else {})
                    result["candidates"] = candidates
                    target["result"] = result
                    target["metrics_refreshed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    state["idea_discovery_runs"] = runs
                    user_state_store.save(cur, user_id, state)
            return {"run_id": run_id, "candidate_count": len(candidates), "metrics_refreshed": True}

        result = idea_discovery.generate(query, payload.get("universe"), _api_key())
        result["candidates"] = _enrich_idea_candidates(
            result.get("candidates") or [], refresh=True,
        )
        run = {
            "run_id": uuid.uuid4().hex,
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "query": query,
            "universe": payload.get("universe") or "",
            "result": result,
            "metrics_refreshed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        with backend.db_connection() as conn, conn.transaction():
            with conn.cursor() as cur:
                state, runs = _locked_idea_state(cur, user_id)
                state["idea_discovery_runs"] = [run, *runs][:8]
                user_state_store.save(cur, user_id, state)
        return {"query": query, "run_id": run["run_id"], "candidate_count": len(result.get("candidates") or [])}
    raise ValueError(f"Unsupported job type: {job_type}")


def _parse_job_types(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    job_types = [piece.strip() for piece in raw.split(",") if piece.strip()]
    legacy = [job_type for job_type in job_types if job_type in LEGACY_IGNORED_JOB_TYPES]
    if legacy:
        print(f"::warning::Ignoring legacy job type(s): {', '.join(legacy)}")
        job_types = [job_type for job_type in job_types if job_type not in LEGACY_IGNORED_JOB_TYPES]
    unknown = [job_type for job_type in job_types if job_type not in backend.JOB_TYPES]
    if unknown:
        raise ValueError(f"Unknown job type(s): {', '.join(unknown)}")
    return job_types or None


def run_once(worker_name: str = "worker", job_types: list[str] | None = None) -> tuple[bool, bool]:
    try:
        job = backend.claim_next_job(worker_name=worker_name, job_types=job_types)
    except Exception as exc:
        _gha_warning(f"Worker could not claim a queued job: {exc}")
        return False, True
    if not job:
        return False, True
    try:
        result = process_job(job)
        backend.complete_job(job["id"], result)
        print(f"completed {job['job_type']} {job.get('ticker') or ''} {job['id']}")
        return True, True
    except Exception as exc:
        try:
            diagnostics = getattr(exc, "diagnostics", None)
            if isinstance(diagnostics, dict):
                backend.fail_job(job["id"], str(exc), result={"research_diagnostics": diagnostics})
            else:
                backend.fail_job(job["id"], str(exc))
        except Exception as fail_exc:
            _gha_warning(f"Could not mark failed job {job.get('id')}: {fail_exc}")
        _gha_warning(f"Queued job failed but worker will continue: {job['job_type']} {job.get('ticker') or ''} {job['id']}: {exc}")
        return True, False


def _run_notifications() -> None:
    try:
        digest_queue = queue_daily_user_digests()
        if digest_queue.get("enabled"):
            print(
                "notification digest queue: "
                f"users={digest_queue['users']} queued={digest_queue['queued']} empty={digest_queue['empty']}"
            )
        else:
            print("notification digest generation disabled")
    except Exception as exc:
        _gha_warning(f"Notification digest generation skipped: {exc}")
    try:
        delivery = drain_notification_outbox(limit=10)
        if delivery.get("enabled"):
            print(
                "notification delivery: "
                f"claimed={delivery['claimed']} sent={delivery['sent']} failed={delivery['failed']}"
            )
        else:
            print("notification delivery disabled")
    except Exception as exc:
        _gha_warning(f"Notification outbox drain skipped: {exc}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Process one queued job and exit.")
    parser.add_argument("--drain", action="store_true", help="Process a batch of queued jobs and exit.")
    parser.add_argument("--loop", action="store_true", help="Continuously process jobs.")
    parser.add_argument("--maintenance", action="store_true", help="Queue stale recurring work before processing jobs.")
    parser.add_argument("--max-jobs", type=int, default=25, help="Maximum jobs to process for --drain.")
    parser.add_argument("--max-runtime-seconds", type=int, default=0, help="Stop --drain before this many seconds elapse.")
    parser.add_argument("--job-types", default="", help="Comma-separated job types this worker may claim.")
    parser.add_argument("--market-max-age-minutes", type=int, default=10, help="Max watchlist market row age before scheduled refresh.")
    parser.add_argument("--sleep", type=float, default=10.0, help="Seconds to sleep when no job is queued.")
    parser.add_argument("--worker-name", default=os.environ.get("WORKER_NAME", "desk-worker"))
    args = parser.parse_args()
    allowed_job_types = _parse_job_types(args.job_types)
    if args.maintenance and args.drain and not allowed_job_types:
        allowed_job_types = SCHEDULED_SAFE_JOB_TYPES
    if args.maintenance and args.drain and not args.max_runtime_seconds:
        args.max_runtime_seconds = SCHEDULED_SAFE_RUNTIME_SECONDS

    if not backend.has_database():
        print("::warning::DATABASE_URL is not configured for this worker environment. "
              "Add the GitHub Actions DATABASE_URL secret to enable background refresh jobs.")
        return 1

    try:
        backend.ensure_backend_schema()
    except Exception as exc:
        _gha_warning(
            "Worker could not connect to the database or prepare backend tables. "
            f"Queued refreshes will try again on the next run. Detail: {exc}"
        )
        return 1
    maintenance_failed = False
    try:
        recovered = backend.recover_stale_running_jobs(max_age_minutes=30, limit=100)
        if recovered:
            print(f"recovered {recovered} stale running job(s)")
    except Exception as exc:
        print(f"stale job recovery skipped: {exc}")
    try:
        retired_pm_jobs = backend.retire_job_type("pm_memo", statuses=("queued", "failed"), limit=500)
        if retired_pm_jobs:
            print(f"retired {retired_pm_jobs} obsolete PM memo job(s)")
    except Exception as exc:
        print(f"obsolete PM memo job retirement skipped: {exc}")
    if args.maintenance:
        try:
            maintenance_jobs = queue_scheduled_backend_maintenance()
            if maintenance_jobs.get("queued"):
                print(f"queued backend maintenance: {', '.join(maintenance_jobs['queued'])}")
        except Exception as exc:
            _gha_warning(f"Backend maintenance queue skipped: {exc}")
            maintenance_failed = True
        if not args.drain:
            _run_notifications()
        if _api_key():
            try:
                retried_reports = backend.retry_failed_jobs(
                    job_type="full_report",
                    error_contains="ANTHROPIC_API_KEY is not configured",
                    limit=20,
                )
                if retried_reports:
                    print(f"requeued {retried_reports} full report key-missing job(s)")
            except Exception as exc:
                print(f"key-missing job retry skipped: {exc}")
        try:
            queued = queue_stale_watchlist_market_scan(
                max_age_minutes=args.market_max_age_minutes,
                limit=100,
            )
            if queued.get("queued"):
                print(f"queued stale watchlist market scan for {len(queued.get('tickers') or [])} ticker(s)")
            else:
                print("scheduled maintenance: market snapshots fresh")
        except Exception as exc:
            print(f"scheduled maintenance skipped: {exc}")
            maintenance_failed = True
        try:
            research = queue_stale_research_refresh(max_age_days=7, limit=3)
            if research.get("queued"):
                print(f"queued stale research refresh for {len(research.get('tickers') or [])} ticker(s)")
            else:
                print(f"scheduled maintenance: {research.get('reason') or 'research current'}")
        except Exception as exc:
            _gha_warning(f"Scheduled research refresh skipped: {exc}")
            maintenance_failed = True
        try:
            outcome_result = score_due_rule_outcomes(max_entries=12)
            print(
                "scheduled outcome scoring: "
                f"{outcome_result.get('scored', 0)} updated, "
                f"{outcome_result.get('alerts', 0)} review alert(s)"
            )
            if outcome_result.get("errors"):
                _gha_warning(f"Outcome scoring incomplete for {len(outcome_result['errors'])} ticker(s); pending evidence remains disclosed.")
                maintenance_failed = True
            for flag in outcome_result.get("flags") or []:
                print(
                    "logic review gate: "
                    f"{flag.get('label')} status={flag.get('status')} "
                    f"n={flag.get('count')} success={flag.get('success_rate_pct')}% "
                    f"decision_return={flag.get('avg_decision_return_pct')}%"
                )
        except Exception as exc:
            _gha_warning(f"Scheduled outcome scoring skipped: {exc}")
            maintenance_failed = True
    if args.drain:
        processed = 0
        failed = 0
        limit = max(1, args.max_jobs)
        started_at = time.monotonic()
        while processed < limit:
            if args.max_runtime_seconds and time.monotonic() - started_at >= args.max_runtime_seconds:
                print(f"drain stopped at {processed} job(s): runtime budget reached")
                break
            did_work, ok = run_once(worker_name=args.worker_name, job_types=allowed_job_types)
            if not did_work:
                break
            if not ok:
                failed += 1
            processed += 1
        print(f"drained {processed} job(s), {failed} failed job(s)")
        if args.maintenance:
            # Build digests after this run's market scan so they see current prices.
            _run_notifications()
        return 1 if failed or maintenance_failed else 0
    if args.once or not args.loop:
        _did_work, ok = run_once(worker_name=args.worker_name, job_types=allowed_job_types)
        return 0 if ok else 1
    while True:
        did_work, _ok = run_once(worker_name=args.worker_name, job_types=allowed_job_types)
        if not did_work:
            time.sleep(args.sleep)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    finally:
        backend.reset_pool()
