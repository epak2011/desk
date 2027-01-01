"""Stable, presentation-neutral payloads for a future public frontend.

This module intentionally contains no trading rules.  It packages canonical
engine output so a web client cannot accidentally develop a second decision
engine with different actions, sizing, or trust semantics.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

import market_news
import missing_history


PUBLIC_CONTRACT_VERSION = 2


def validated_next_earnings(
    fields: Mapping[str, Any], *, as_of: datetime | None = None,
) -> dict[str, Any]:
    """Return only a genuinely future earnings event."""
    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    raw_date = fields.get("earnings_date")
    try:
        supplied_days = float(fields.get("earnings_days")) if fields.get("earnings_days") is not None else None
    except (TypeError, ValueError):
        supplied_days = None
    parsed = None
    if raw_date not in (None, ""):
        try:
            parsed = datetime.fromisoformat(str(raw_date).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            parsed = None
    if parsed is not None:
        days = (parsed.astimezone(timezone.utc).date() - now.astimezone(timezone.utc).date()).days
        if days >= 0:
            return {
                "date": parsed.isoformat(), "days": days,
                "expected_eps": fields.get("expected_eps"),
                "status": "confirmed_upcoming", "verified": True, "reason": None,
            }
    elif raw_date in (None, "") and supplied_days is not None and supplied_days >= 0:
        return {
            "date": None, "days": int(supplied_days), "expected_eps": fields.get("expected_eps"),
            "status": "unconfirmed", "verified": False,
            "reason": "The provider supplied a day count without a confirmed date.",
        }
    return {
        "date": None, "days": None, "expected_eps": None,
        "status": "unconfirmed", "verified": False,
        "reason": "The provider did not supply a confirmed future earnings date.",
    }


def _parsed_utc(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _freshness(value: Any, *, max_age_days: int) -> dict[str, Any]:
    parsed = _parsed_utc(value)
    if parsed is None:
        return {"status": "unknown", "as_of": None, "age_hours": None, "refresh_required": True}
    age_hours = max(0.0, (datetime.now(timezone.utc) - parsed).total_seconds() / 3600)
    stale = age_hours > max(1, int(max_age_days)) * 24
    return {
        "status": "stale" if stale else "fresh", "as_of": parsed.isoformat(),
        "age_hours": round(age_hours, 1), "refresh_required": stale,
    }


def validated_analyst_consensus(fields: Mapping[str, Any], *, price: float | None) -> dict[str, Any]:
    freshness = _freshness(fields.get("analyst_data_as_of"), max_age_days=7)
    if freshness["status"] != "fresh":
        return {
            "rating": None, "analyst_count": None, "target": None, "upside_pct": None,
            "status": "unverified", "verified": False,
            "reason": "Analyst data is undated or older than seven days.", "freshness": freshness,
        }
    try:
        target = float(fields.get("analyst_target")) if fields.get("analyst_target") is not None else None
    except (TypeError, ValueError):
        target = None
    upside = ((target / price - 1) * 100) if target is not None and price else None
    return {
        "rating": fields.get("analyst_rec"), "analyst_count": fields.get("analyst_n"),
        "target": target, "upside_pct": upside, "status": "current_snapshot",
        "verified": True, "reason": None, "freshness": freshness,
    }

PAGE_CONTRACTS = [
    {"key": "strategies", "label": "Strategies", "route": "/strategies", "endpoint": "/v1/strategies", "auth": "public", "status": "shared", "sections": ["verdict", "scope", "comparison", "results", "periods", "method", "quality", "next_steps"], "response_keys": ["strategies", "studies", "quality", "limitations", "next_steps"]},
    {"key": "today", "label": "Today", "route": "/watchlist", "endpoint": "/v1/watchlist", "auth": "required", "status": "redirect", "redirect_to": "/watchlist", "sections": [], "response_keys": []},
    {"key": "market", "label": "Market", "route": "/market", "endpoint": "/v1/regime", "auth": "public", "status": "shared", "sections": ["outlook", "entry_timing", "todays_context", "market_highlights", "market_implications", "forward_watch", "framework_gauges", "market_news", "crypto_regime", "metric_guide"], "response_keys": ["regime"]},
    {"key": "analyze", "label": "Analyze", "route": "/analyze/{ticker}", "endpoint": "/v1/decisions/{ticker}", "auth": "public", "status": "shared", "sections": ["decision_header", "hero", "company_overview", "decision_evidence", "why_action", "call_changes", "technical_picture", "portfolio_manager", "full_research_report"], "response_keys": ["decision", "security_profile", "research", "analyze_page"]},
    {"key": "watchlist", "label": "Watchlist", "route": "/watchlist", "endpoint": "/v1/watchlist", "auth": "required", "status": "shared", "sections": ["workflow_summary", "needs_attention_rows", "watchlist_rows"], "response_keys": ["summary", "items", "groups", "sortable_columns", "sort"]},
    {"key": "alerts", "label": "Alerts", "route": "/alerts", "endpoint": "/v1/attention", "auth": "required", "status": "shared", "sections": ["attention_inbox"], "response_keys": ["events"]},
    {"key": "ideas", "label": "Ideas", "route": "/ideas", "endpoint": "/v1/ideas", "auth": "required", "status": "shared", "sections": ["screen_request", "saved_screens", "criteria", "candidates", "evidence", "verify_next"], "response_keys": ["ideas", "generation"]},
    {"key": "calibration", "label": "Calibration", "route": "/calibration", "endpoint": "/v1/calibration", "auth": "required", "status": "shared", "sections": ["evidence_summary", "cash_spy_comparison", "cohorts", "outcomes", "review_cases", "shadow_rules"], "response_keys": ["calibration", "calibration.directional_families", "calibration.evidence_quality", "calibration.non_overlapping_families", "shadow_rules"]},
    {"key": "health", "label": "System Health", "route": "/health", "endpoint": "/v1/system-health", "auth": "required", "status": "shared", "sections": ["status", "coverage", "issues", "worker_jobs", "checks"], "response_keys": ["status", "coverage", "issues", "worker_jobs", "checks"]},
    {"key": "methodology", "label": "Methodology", "route": "/methodology", "endpoint": "/v1/methodology", "auth": "public", "status": "shared", "sections": ["disclaimer", "actions", "methodology_sections", "quality_classifications"], "response_keys": ["disclaimer", "actions", "sections", "quality_classifications"]},
    {"key": "engine_updates", "label": "Engine Updates", "route": "/engine-updates", "endpoint": "/v1/operator/engine-updates", "auth": "owner", "status": "shared", "sections": ["rules_releases", "change_log", "validation"], "response_keys": ["updates"]},
]


QUALITY_CLASSIFICATIONS = [
    {"tier": "A", "label": "Quality A", "description": "Durable category leader; core-position candidate."},
    {"tier": "B", "label": "Quality B", "description": "Real moat with timing or execution risk; tactical and selective."},
    {"tier": "Speculative", "label": "Speculative", "description": "Real upside with binary risk; size accordingly."},
    {"tier": "Avoid", "label": "Quality Avoid", "description": "Structurally weak business; do not engage."},
]


def app_manifest_payload() -> dict[str, Any]:
    """Publish the backend-owned page map every frontend must implement."""
    pages = [dict(page) for page in PAGE_CONTRACTS]
    fingerprint = hashlib.sha256(json.dumps(pages, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
    return {
        "contract_version": PUBLIC_CONTRACT_VERSION,
        "contract_fingerprint": fingerprint,
        "meta": response_meta(engine_version="saved-canonical-output", freshness="live"),
        "navigation": [page["key"] for page in pages],
        "pages": pages,
        "rules": {
            "backend_is_authoritative": True,
            "render_endpoint_payload_directly": True,
            "preserve_section_order": True,
            "preserve_backend_labels_and_copy": True,
            "no_client_decision_logic": True,
            "no_placeholder_market_data": True,
            "research_may_not_override_action": True,
            "show_data_as_of_on_every_page": True,
            "stale_state_must_be_red": True,
            "disable_actionable_language_when_blocked": True,
        },
    }


def ideas_payload(runs: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Package saved thematic screens without inventing candidate data."""
    safe_runs = []
    for run in runs:
        result = run.get("result") if isinstance(run.get("result"), Mapping) else {}
        candidates = []
        for candidate in result.get("candidates") or []:
            if not isinstance(candidate, Mapping):
                continue
            candidates.append({key: candidate.get(key) for key in (
                "ticker", "company", "score", "theme_fit", "financial_fit", "why_it_matters",
                "risks", "caveats", "evidence", "verify_next", "sources",
                "_name", "_price", "_change", "_action", "_action_confidence", "_state",
                "_rs", "_market_cap", "_sector", "_industry", "_revenue_growth",
                "_revenue_growth_pct",
                "_debt_equity", "_earnings_days", "_data_as_of", "_data_freshness", "_starter",
                "_metrics_error",
            ) if key in candidate})
        safe_runs.append({
            "run_id": run.get("run_id"),
            "created_at": run.get("ts") or run.get("created_at"),
            "query": run.get("query"),
            "universe": run.get("universe"),
            "criteria": list(result.get("criteria") or []),
            "summary": result.get("summary"),
            "research_as_of": result.get("research_as_of"),
            "web_researched": bool(result.get("web_researched")),
            "sources": list(result.get("sources") or []),
            "candidates": candidates,
            "metrics_refreshed_at": run.get("metrics_refreshed_at"),
        })
    latest_at = next((row.get("created_at") for row in safe_runs if row.get("created_at")), None)
    return {
        "contract_version": PUBLIC_CONTRACT_VERSION,
        "meta": response_meta(data_as_of=latest_at, freshness="fresh" if latest_at else "unknown"),
        "ideas": safe_runs,
        "count": len(safe_runs),
        "generation": {
            "available": True,
            "request_url": "/v1/ideas/requests",
            "method": "POST",
            "poll_url_template": "/v1/idea-requests/{request_id}",
            "max_candidates": 8,
            "thematic_score_is_not_action": True,
        },
        "management": {
            "rerun_url_template": "/v1/ideas/{run_id}/rerun",
            "refresh_metrics_url_template": "/v1/ideas/{run_id}/metrics/requests",
            "delete_url_template": "/v1/ideas/{run_id}",
            "export_format": "client_csv_json",
        },
    }


def methodology_payload() -> dict[str, Any]:
    """Canonical public explanation of the decision system and its limits."""
    return {
        "contract_version": PUBLIC_CONTRACT_VERSION,
        "meta": response_meta(engine_version="rules-2026.12-b", freshness="live"),
        "title": "How Trading Desk works",
        "disclaimer": "Trading Desk is research and decision support for educational and informational purposes. It does not provide personalized investment advice, execute trades, or guarantee outcomes.",
        "actions": [
            {"key": "enter", "meaning": "Evidence and upside justify initiating exposure."},
            {"key": "accumulate", "meaning": "The setup supports adding to existing exposure."},
            {"key": "watch", "meaning": "The thesis may be constructive, but a named trigger or better entry is still required."},
            {"key": "hold_off", "meaning": "Evidence or timing is not ready; do not initiate or add yet."},
            {"key": "avoid", "meaning": "Current risk/reward does not justify exposure."},
            {"key": "insufficient_history", "label": "Not enough price history",
             "meaning": "Fewer than 200 daily bars are available, so no entry or exit signal is issued."},
        ],
        "sections": [
            {"title": "Decision methodology", "body": "Deterministic rules produce the action, sizing, trigger, and invalidation. AI supplies research and dissent but cannot silently replace the rules action. Every signal carries an engine version and auditable decision receipt."},
            {"title": "Market data", "body": "Prices and indicators may be delayed, incomplete, adjusted, or temporarily unavailable. Data trust and freshness travel with the decision; blocked decisions should not be executed. With fewer than 200 daily bars, Trading Desk shows Not enough price history and issues no decision."},
            {"title": "Performance evidence", "body": "Directional calls use independent cohorts and 5-, 14-, and 30-session paths. Watch and Hold Off are evaluated as patience systems. Small samples are calibration evidence, not proof of future performance."},
            {"title": "Research boundary", "body": "Company research can explain, challenge, or add context to a call. It never changes the canonical action unless the deterministic engine itself changes."},
            {"title": "Privacy", "body": "Private accounts can store watchlists, holdings, notes, settings, research, and decision history. Public demo activity is not saved."},
            {"title": "Risk disclosure", "body": "Investing involves loss of principal. Signals can fail, gaps can bypass stops, and historical results do not predict future returns. Verify important information independently before acting."},
        ],
        "quality_classifications": QUALITY_CLASSIFICATIONS,
    }


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def response_meta(
    *,
    generated_at: str | None = None,
    engine_version: str | None = None,
    data_as_of: str | None = None,
    freshness: str = "unknown",
    request_id: str | None = None,
    refresh_url: str | None = None,
    refresh_method: str = "POST",
) -> dict[str, Any]:
    """Metadata every frontend response can render without interpreting rules."""
    normalized_freshness = str(freshness or "unknown").lower()
    is_stale = normalized_freshness in {"stale", "blocked", "expired"}
    return {
        "contract_version": PUBLIC_CONTRACT_VERSION,
        "generated_at": generated_at or _iso_now(),
        "engine_version": engine_version or "unknown",
        "data_as_of": data_as_of,
        "freshness": freshness,
        "stale": is_stale,
        "refresh_required": is_stale,
        "refresh": {
            "available": bool(refresh_url),
            "url": refresh_url,
            "method": refresh_method if refresh_url else None,
        },
        "display": {
            "show_data_as_of": True,
            "stale_color": "red",
            "disable_actionable_language_when_blocked": True,
        },
        "request_id": request_id,
    }


def error_payload(
    code: str,
    message: str,
    *,
    retryable: bool = False,
    request_id: str | None = None,
    detail: str | None = None,
) -> dict[str, Any]:
    """Stable, non-secret error shape for web and mobile clients."""
    error = {
        "code": str(code or "unknown_error"),
        "message": str(message or "Trading Desk could not complete this request."),
        "retryable": bool(retryable),
    }
    if detail:
        error["detail"] = str(detail)
    return {"meta": response_meta(request_id=request_id), "error": error}


def _public_receipt(receipt: Mapping[str, Any]) -> dict[str, Any]:
    allowed = (
        "schema_version",
        "receipt_id",
        "ticker",
        "captured_at",
        "engine_version",
        "action",
        "price",
        "market_regime",
        "setup_score",
        "confidence",
        "entry_size",
        "setup_stage",
        "top_factors",
        "primary_risk",
        "trigger",
        "invalidation",
        "data_trust",
        "attribution",
        "source",
        "change_summary",
    )
    public = {key: receipt.get(key) for key in allowed if key in receipt}
    if receipt.get("history"):
        public["history"] = missing_history.public_history(receipt["history"])
    return public


def _decision_freshness(captured_at: Any, stored: Any) -> str:
    """Age a saved decision at read time with the same one-day limit as the Analyze section."""
    stored = str(stored or "").lower()
    if stored in {"stale", "blocked", "expired"}:
        return stored
    stamp = _parsed_utc(captured_at)
    if stamp is not None and (stamp - datetime.now(timezone.utc)).total_seconds() > 300:
        return "unknown"
    return _freshness(captured_at, max_age_days=1)["status"]


def decision_payload(
    receipt: Mapping[str, Any],
    *,
    portfolio_context: Mapping[str, Any] | None = None,
    research: Mapping[str, Any] | None = None,
    security_profile: Mapping[str, Any] | None = None,
    analyze_page: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the single canonical decision response consumed by any UI."""
    receipt = missing_history.enforce_receipt(receipt)
    trust = receipt.get("data_trust") or {}
    input_snapshot = receipt.get("input_snapshot") or {}
    executable = bool(trust.get("executable", True)) if isinstance(trust, Mapping) else True
    decision = _public_receipt(receipt)
    from trigger_presentation import entry_trigger_display
    display = entry_trigger_display(receipt)
    if display["status"] == "undefined":
        decision["trigger"] = {"text": display["text"], "price": None}
    data_as_of = (
        trust.get("as_of") if isinstance(trust, Mapping) else None
    ) or (
        input_snapshot.get("source_as_of") if isinstance(input_snapshot, Mapping) else None
    ) or receipt.get("captured_at")
    return {
        "contract_version": PUBLIC_CONTRACT_VERSION,
        "meta": response_meta(
            generated_at=str(receipt.get("captured_at") or "") or None,
            engine_version=str(receipt.get("engine_version") or "unknown"),
            data_as_of=str(data_as_of or "") or None,
            freshness=_decision_freshness(receipt.get("captured_at") or data_as_of, trust.get("freshness") if isinstance(trust, Mapping) else None),
            refresh_url=f"/v1/decisions/{str(receipt.get('ticker') or '').upper()}/requests",
        ),
        "decision": decision,
        "security_profile": dict(security_profile or {}),
        "portfolio_context": dict(portfolio_context or {}),
        "research": dict(research or {"status": "unavailable"}),
        "analyze_page": dict(analyze_page or {}),
        "executable": executable,
    }


def analyze_page_payload(
    ticker: str,
    *,
    rule: Mapping[str, Any] | None = None,
    market: Mapping[str, Any] | None = None,
    report: Mapping[str, Any] | None = None,
    memo: Mapping[str, Any] | None = None,
    research: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a complete, ready-to-render Analyze page without UI inference."""
    rule = missing_history.enforce_rule(rule if isinstance(rule, Mapping) else {})
    market = market if isinstance(market, Mapping) else {}
    report = report if isinstance(report, Mapping) else {}
    memo = memo if isinstance(memo, Mapping) else {}
    research = research if isinstance(research, Mapping) else {}
    if missing_history.is_insufficient(rule):
        report, memo = {"meta": missing_history.provider_facts(report, market)}, {}
        research = research_payload(ticker, report=report, memo=memo, market=market, rule=rule)
    receipt = rule.get("decision_receipt") if isinstance(rule.get("decision_receipt"), Mapping) else {}
    trigger = receipt.get("trigger") if isinstance(receipt.get("trigger"), Mapping) else {}
    invalidation = receipt.get("invalidation") if isinstance(receipt.get("invalidation"), Mapping) else {}
    action = str(receipt.get("action") or rule.get("action") or "").lower()

    def first(*values):
        return next((value for value in values if value not in (None, "", [], {})), None)

    def number(value):
        try:
            parsed = None if value is None else float(value)
            return parsed if parsed is not None and math.isfinite(parsed) else None
        except (TypeError, ValueError):
            return None

    def text_items(value, limit=8):
        if not isinstance(value, (list, tuple)):
            return []
        return [str(item).strip() for item in value if str(item or "").strip()][:limit]

    action_labels = {
        "enter": "Enter", "enter_now": "Enter", "accumulate": "Accumulate", "watch": "Watch",
        "hold_off": "Hold Off", "avoid": "Avoid", missing_history.ACTION: missing_history.LABEL,
    }
    wait_action = action in {"watch", "hold_off"}
    entry_size = first(receipt.get("entry_size"), rule.get("entry_size"))
    if entry_size in (None, "") and wait_action:
        entry_size = "0% — wait for an actionable call"
    entry_text = first(trigger.get("text"), rule.get("trigger_summary"), rule.get("entry_status"))
    from trigger_presentation import entry_trigger_display
    trigger_display = entry_trigger_display(receipt, rule)
    if trigger_display["status"] in {"undefined", "level_reached"}:
        entry_text = trigger_display["text"]
    constraint = first(
        rule.get("extension_overlay_reason"), rule.get("reward_risk_gate_reason"),
        rule.get("matrix_reason"), receipt.get("primary_risk"),
    )
    change_text = first(invalidation.get("text"), entry_text, "Reassess when the technical structure changes.")
    if trigger_display["status"] == "undefined" and action in {"hold_off", "avoid", "watch"}:
        change_text = "A new entry setup must clear the active blockers; the current quote is not a buy trigger."

    setup_breakdown = rule.get("setup_score_breakdown") if isinstance(rule.get("setup_score_breakdown"), Mapping) else {}
    setup_components = []
    for component in setup_breakdown.get("components") or []:
        if isinstance(component, Mapping):
            setup_components.append({
                "label": component.get("label"), "points": number(component.get("points")),
                "max_points": number(component.get("max_points")), "note": component.get("note"),
            })
    checks = [
        {"key": "trend", "label": "Trend", "passed": bool(number(rule.get("price")) and number(rule.get("ma50")) and number(rule.get("ma200")) and number(rule.get("price")) > number(rule.get("ma50")) and number(rule.get("price")) > number(rule.get("ma200")))},
        {"key": "relative_strength", "label": "Relative strength", "passed": bool(number(rule.get("rs")) and number(rule.get("rs")) >= 1)},
        {"key": "reward_risk", "label": "Reward/risk", "passed": bool((number(rule.get("reward_risk")) is not None and number(rule.get("reward_risk")) >= 1.3) or action in {"enter", "enter_now"})},
        {"key": "trigger", "label": "Trigger", "passed": bool(rule.get("trigger_fired") or action in {"enter", "enter_now"})},
        {"key": "volume", "label": "Volume", "passed": bool(number(rule.get("vol_ratio")) is not None and number(rule.get("vol_ratio")) >= 0.8)},
    ]
    why = text_items(receipt.get("top_factors"))
    if constraint and str(constraint) not in why:
        why.append(str(constraint))
    changes = []
    if entry_text and trigger_display["status"] != "undefined":
        changes.append({"kind": "upgrade", "text": str(entry_text)})
    if invalidation.get("text"):
        changes.append({"kind": "invalidate", "text": str(invalidation.get("text"))})

    price = number(first(rule.get("price"), market.get("price")))
    ma20, ma50, ma200 = number(rule.get("ma20")), number(rule.get("ma50")), number(rule.get("ma200"))
    rs, tech_delta, vol_ratio = number(rule.get("rs")), number(rule.get("tech_delta")), number(rule.get("vol_ratio"))
    range_position = number(rule.get("pct_of_52w_range"))
    rs_delta = number(rule.get("rs_delta"))
    # Match Streamlit's technical_picture_rows, not a second set of simplified
    # frontend cutoffs. Missing readings remain unavailable, never bearish facts.
    technical = []

    def technical_row(key, label, status, detail):
        technical.append({"key": key, "label": label, "status": status, "detail": detail})

    if price is None or not ma50 or not ma200:
        technical_row("trend", "Trend", "Pending", "Moving-average data is incomplete.")
    elif price > ma50 and price > ma200:
        technical_row("trend", "Trend", "Strong", "Above both major moving averages.")
    elif price > ma200 and price < ma50:
        technical_row("trend", "Trend", "Repairing", "Long-term trend intact, short-term trend still below the 50-day.")
    elif price < ma200 and price > ma50:
        technical_row("trend", "Trend", "Transition", "Short-term reclaim underway, but still below the 200-day.")
    else:
        technical_row("trend", "Trend", "Weak", "Below both major moving averages.")
    if tech_delta is None:
        technical_row("momentum", "Momentum", "Unavailable", "Momentum reading unavailable.")
    elif tech_delta >= 1.5:
        technical_row("momentum", "Momentum", "Accelerating", "Technical score is improving over the last 10 sessions.")
    elif tech_delta <= -1.5:
        technical_row("momentum", "Momentum", "Fading", "Technical score is deteriorating over the last 10 sessions.")
    else:
        technical_row("momentum", "Momentum", "Flat", "No clear acceleration or rollover yet.")
    if rs is None:
        technical_row("strength", "Strength", "Unavailable", "Relative-strength reading unavailable.")
    elif rs >= 1.05 and rs_delta is not None and rs_delta > 0:
        technical_row("strength", "Strength", "Leading", "Outperforming the S&P 500 and the lead is widening.")
    elif rs >= 1:
        technical_row("strength", "Strength", "Positive", "Outperforming the S&P 500.")
    elif rs >= 0.95:
        technical_row("strength", "Strength", "Neutral", "Roughly tracking the S&P 500.")
    else:
        technical_row("strength", "Strength", "Lagging", "Underperforming the S&P 500.")
    if vol_ratio is None:
        technical_row("volume", "Volume", "Unavailable", "Volume reading unavailable.")
    elif vol_ratio >= 1.25:
        technical_row("volume", "Volume", "Confirming", f"Participation is above average at {vol_ratio:.1f}x the 20-day average.")
    elif vol_ratio <= 0.75:
        technical_row("volume", "Volume", "Light", f"Participation is thin at {vol_ratio:.1f}x the 20-day average.")
    else:
        technical_row("volume", "Volume", "Normal", "Participation is near the 20-day average.")
    if range_position is None:
        technical_row("location", "Location", "Unavailable", "52-week range reading unavailable.")
    elif range_position >= 85:
        technical_row("location", "Location", "Upper range", "Near the top of the 52-week range.")
    elif range_position >= 50:
        technical_row("location", "Location", "Upper half", "Holding in the upper half of the 52-week range.")
    elif range_position >= 20:
        technical_row("location", "Location", "Lower half", "Still in the lower half of the 52-week range.")
    else:
        technical_row("location", "Location", "Near lows", "Near the bottom of the 52-week range.")
    history = missing_history.public_history(receipt.get("history") or rule.get("history"))
    insufficient = missing_history.is_insufficient(rule)
    if insufficient:
        technical[0] = {"key": "trend", "label": "Trend", "status": "Unavailable",
                        "detail": "The 200-day average needs 200 daily bars."}
        low, high = number(history.get("range_low")), number(history.get("range_high"))
        technical[-1] = ({"key": "location", "label": "Location", "status": "Partial range",
                          "detail": f"Closes since {history.get('first_bar') or 'the first available bar'} "
                                    f"range from ${low:,.2f} to ${high:,.2f}."}
                         if low is not None and high is not None else
                         {"key": "location", "label": "Location", "status": "Unavailable",
                          "detail": "A 52-week range is not available yet."})
    elif history and history.get("ma200_slope_status") == "unavailable":
        technical_row("ma200_slope", "200-day slope", "Unavailable",
                      "The slope of the 200-day average needs 250 daily bars.")

    meta = report.get("meta") if isinstance(report.get("meta"), Mapping) else {}
    quality = research.get("quality") if isinstance(research.get("quality"), Mapping) else {}
    report_generated = first(research.get("generated_at"), report.get("_worker_generated_at"), report.get("generated_at"))
    full_report_available = bool(research.get("decision_memo"))
    full_report_status = (
        "stale" if research.get("status") == "stale"
        else ("ready" if full_report_available else "unavailable")
    )
    profile_fields = {
        key: first(meta.get(key), (market.get("security_profile") or {}).get(key) if isinstance(market.get("security_profile"), Mapping) else None)
        for key in (
            "earnings_date", "earnings_days", "expected_eps", "analyst_rec", "analyst_target", "analyst_n", "analyst_data_as_of",
            "forward_pe", "trailing_pe", "peg", "ev_ebitda", "debt_to_equity", "earnings_growth",
            "revenue_growth", "gross_margins", "operating_margins", "profit_margins",
        )
    }
    next_earnings = validated_next_earnings(profile_fields)
    analyst_consensus = validated_analyst_consensus(profile_fields, price=price)
    market_as_of = first(market.get("updated_at"), market.get("ts"), receipt.get("captured_at"))
    profile = market.get("security_profile") if isinstance(market.get("security_profile"), Mapping) else {}
    section_freshness = {
        "decision": _freshness(first(receipt.get("captured_at"), market_as_of), max_age_days=1),
        "technical_picture": _freshness(market_as_of, max_age_days=1),
        "fundamentals": _freshness(first(profile.get("updated_at"), market_as_of), max_age_days=2),
        "analyst_consensus": analyst_consensus["freshness"],
        "research": {
            "status": research.get("status") or "unknown", "as_of": report_generated,
            "refresh_required": bool(research.get("refresh_required") or research.get("status") == "stale"),
            "reasons": list(research.get("stale_reasons") or []),
        },
    }
    page = {
        "schema_version": 1,
        "ticker": str(ticker or "").upper(),
        "hero": {
            "action": action, "action_label": action_labels.get(action, action.replace("_", " ").title()),
            "size_now": entry_size, "entry_label": "Entry trigger" if wait_action else "Execution",
            "entry_trigger": {"text": entry_text, "price": number(trigger.get("price"))},
            "trigger_status": trigger_display["status"],
            "entry_blocking_reason": trigger_display["blocking_reason"],
            "active_constraint": constraint,
            "what_changes_the_call": {"text": change_text, "price": number(invalidation.get("price"))},
        },
        "decision_evidence": {
            "setup_quality": {"score": number(first(setup_breakdown.get("score"), rule.get("setup_score"))), "components": setup_components},
            "confidence": first(receipt.get("confidence"), rule.get("decision_confidence"), rule.get("confidence")),
            "reward_risk": number(rule.get("reward_risk")),
            "setup_stage": first(rule.get("entry_status"), receipt.get("setup_stage"), rule.get("state")),
            "checks": checks,
            "passed_count": sum(1 for item in checks if item["passed"]),
            "total_count": len(checks),
            "data_trust": dict(receipt.get("data_trust") or {}),
        },
        "why_action": {"title": f"Why {action_labels.get(action, action).upper()}", "items": why},
        "call_changes": changes,
        "execution_plan": {
            "entry_label": "Reference price — not an entry signal" if trigger_display["status"] == "undefined" else "Entry",
            "entry": number(first(rule.get("entry"), trigger.get("price"))),
            "stop": number(first(rule.get("stop"), invalidation.get("price"))),
            "target_1": number(rule.get("t1")), "target_2": number(rule.get("t2")),
            "size": entry_size,
            "reward_risk": number(rule.get("reward_risk")),
            "trigger_fired": bool(rule.get("trigger_fired")),
        },
        "technical_evidence": {
            key: number(rule.get(key)) for key in (
                "price", "ma20", "ma50", "ma100", "ma200", "rsi14", "rs", "rs_delta",
                "tech_delta", "vol_ratio", "pct_of_52w_range", "support", "resistance", "atr_pct",
            )
        },
        "technical_picture": technical,
        "portfolio_manager": {
            "research_status": research.get("status") or "unavailable",
            "research_completeness": research.get("completeness") or "unavailable",
            "provenance": research.get("provenance") or "unverified",
            "generation_status": research.get("generation_status") or "unavailable",
            "retry_required": bool(research.get("retry_required")),
            "status_label": research.get("display_label"),
            "generated_at": research.get("generated_at"),
            "selection": dict(research.get("selection") or {}),
            "quality": dict(quality),
            "quality_classifications": QUALITY_CLASSIFICATIONS,
            "thesis": research.get("thesis"), "drivers": list(research.get("drivers") or []),
            "risks": list(research.get("risks") or []), "valuation": research.get("valuation"),
            "timing_watchpoint": research.get("timing_watchpoint"),
            "deep_dive": dict(research.get("deep_dive") or {}),
            "next_earnings": next_earnings,
            "analyst_consensus": analyst_consensus,
            "lynch_check": {key: profile_fields.get(key) for key in ("earnings_growth", "peg", "forward_pe", "debt_to_equity")},
        },
        "full_research_report": {
            # A rules-backed PM summary is useful, but it is not a completed
            # research report. Keep these states separate so clients cannot
            # label a fallback snapshot "Ready" beside an unavailable report.
            "status": full_report_status, "available": full_report_available,
            "generated_at": report_generated, "request_endpoint": f"/v1/decisions/{str(ticker or '').upper()}/research/requests",
            "polling_note": "POST the request endpoint when signed in, then poll the returned poll_url until ready.",
            "sections": {
                "decision_memo": research.get("decision_memo"),
                "technical_narrative": research.get("technical_narrative"),
                "portfolio_manager_view": research.get("pm_narrative"),
            },
        },
        "section_freshness": section_freshness,
    }
    if history:
        page["history"] = history
    if insufficient:
        message = history["message"]
        page["hero"] = {
            "action": missing_history.ACTION, "action_label": missing_history.LABEL,
            "size_now": None, "entry_label": "Entry trigger",
            "entry_trigger": {"text": missing_history.NO_TRIGGER, "price": None},
            "trigger_status": "undefined", "entry_blocking_reason": message, "active_constraint": message,
            "what_changes_the_call": {"text": missing_history.NEXT_STEP, "price": None},
        }
        page["decision_evidence"].update(setup_quality={"score": None, "components": []}, confidence="Unavailable",
                                         reward_risk=None, setup_stage=missing_history.LABEL,
                                         checks=[], passed_count=0, total_count=0)
        page["why_action"] = {"title": "Why there is no decision", "items": [message]}
        page["call_changes"] = []
        page["execution_plan"] = {"entry_label": "Entry", "entry": None, "stop": None, "target_1": None,
                                  "target_2": None, "size": None, "reward_risk": None, "trigger_fired": False}
        page["portfolio_manager"]["quality_classifications"] = []
        page["company_context"] = missing_history.company_context(meta)
    return page


def security_profile_payload(
    ticker: str,
    *,
    report: Mapping[str, Any] | None = None,
    market: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return stable company metadata without exposing provider payloads."""
    report = report if isinstance(report, Mapping) else {}
    market = market if isinstance(market, Mapping) else {}
    report_meta = report.get("meta") if isinstance(report.get("meta"), Mapping) else {}
    market_profile = market.get("security_profile") if isinstance(market.get("security_profile"), Mapping) else {}

    def first(key: str):
        return next(
            (source.get(key) for source in (report_meta, market_profile, market) if source.get(key) not in (None, "")),
            None,
        )

    fields = (
        "company_name", "quote_type", "asset_category", "sector", "industry",
        "market_cap", "short_pct_float", "institutional_ownership_pct",
        "dividend_yield", "earnings_date", "earnings_days", "expected_eps",
        "analyst_rec", "analyst_target", "analyst_n", "analyst_data_as_of", "forward_pe", "trailing_pe",
        "peg", "ev_ebitda", "debt_to_equity", "earnings_growth", "revenue_growth",
    )
    safe_fields = {key: first(key) for key in fields}
    next_earnings = validated_next_earnings(safe_fields)
    safe_fields["earnings_date"] = next_earnings["date"]
    safe_fields["earnings_days"] = next_earnings["days"]
    safe_fields["earnings_status"] = next_earnings["status"]
    safe_fields["earnings_verified"] = next_earnings["verified"]
    safe_fields["earnings_reason"] = next_earnings["reason"]
    analyst = validated_analyst_consensus(safe_fields, price=None)
    safe_fields["analyst_rec"] = analyst["rating"]
    safe_fields["analyst_target"] = analyst["target"]
    safe_fields["analyst_n"] = analyst["analyst_count"]
    safe_fields["analyst_status"] = analyst["status"]
    safe_fields["analyst_verified"] = analyst["verified"]
    safe_fields["analyst_reason"] = analyst["reason"]
    return {
        "ticker": str(ticker or "").upper(),
        **safe_fields,
        "updated_at": first("updated_at"),
    }


def research_payload(
    ticker: str,
    *,
    report: Mapping[str, Any] | None = None,
    memo: Mapping[str, Any] | None = None,
    market: Mapping[str, Any] | None = None,
    rule: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Normalize saved AI research without allowing it to alter the rule decision."""
    report = report if isinstance(report, Mapping) else {}
    memo = memo if isinstance(memo, Mapping) else {}
    market = market if isinstance(market, Mapping) else {}
    rule = rule if isinstance(rule, Mapping) else {}
    if missing_history.is_insufficient(rule):
        # Generated research mixes company analysis with technical trade calls.
        # Only provider metadata is carried forward.
        report, memo = {"meta": missing_history.provider_facts(report, market)}, {}

    # Streamlit writes pm_memos; background full-report jobs write
    # research_reports. Choose one genuine research revision before extracting
    # fields. A newer fallback is not a newer successful memo.
    original_report = report
    memo_parts = dict(memo)
    for wrapper in ("view", "pm"):
        nested = memo.get(wrapper)
        if isinstance(nested, Mapping):
            memo_parts = {**nested, **{key: value for key, value in memo_parts.items() if key != wrapper}}
    memo_bullets = memo_parts.get("bullets") if isinstance(memo_parts.get("bullets"), Mapping) else {}
    for key in ("thesis", "drivers", "risks", "valuation", "timing_watchpoint"):
        if not memo_parts.get(key) and memo_bullets.get(key):
            memo_parts[key] = memo_bullets[key]

    def successful_candidate(value):
        if not isinstance(value, Mapping):
            return False
        bullets = value.get("bullets") if isinstance(value.get("bullets"), Mapping) else {}
        thesis = str(value.get("thesis") or bullets.get("thesis") or "").strip()
        source = str(value.get("_source") or value.get("source") or "").lower()
        text = " ".join(str(value.get(key) or "") for key in ("thesis", "risks", "valuation")).lower()
        return bool(thesis) and not (
            any(marker in source for marker in ("rules fallback", "static", "identity guard", "refresh failed", "not generated", "error:"))
            or thesis.lower().startswith(("no generated pm thesis", "no thesis on file", "pm research has not produced"))
            or "claude pm research did not complete" in text
            or "valuation requires a successful pm memo refresh" in text
        )

    def research_time(value, parent=None):
        parent = parent or {}
        for container in (value, parent):
            for key in ("_worker_generated_at", "generated_at", "updated_at", "ts"):
                stamp = _parsed_utc(container.get(key))
                if stamp is not None:
                    return stamp
        return datetime.min.replace(tzinfo=timezone.utc)

    report_pm = report.get("pm") if isinstance(report.get("pm"), Mapping) else {}
    report_dossier = report.get("dossier") if isinstance(report.get("dossier"), Mapping) else {}
    candidates = []
    for key, value, priority, parent in (
        ("dossier", report_dossier, 3, report),
        ("report_pm", report_pm, 2, report),
        ("saved_memo", memo_parts, 1, {}),
    ):
        if successful_candidate(value):
            candidates.append((research_time(value, parent), priority, key, value))
    selected_key = max(candidates, key=lambda item: (item[0], item[1]))[2] if candidates else None
    if selected_key == "saved_memo":
        # Do not stamp an old saved memo with a failed report's new date or
        # validate it against that failed attempt's unrelated market anchors.
        report = {"meta": dict(report.get("meta") or {}), "pm": dict(memo_parts)}
        for key in ("_worker_generated_at", "generated_at", "_market_price", "_rule_action", "_earnings_date", "_fundamentals_fingerprint"):
            if key in memo_parts:
                report[key] = memo_parts[key]
        memo = memo_parts
    elif selected_key == "report_pm":
        # A failed dossier must not taint the successful compact PM revision.
        chosen_pm = dict(report_pm)
        if not chosen_pm.get("quality") and not report_dossier.get("_source") and report_dossier.get("quality"):
            chosen_pm["quality"] = report_dossier["quality"]
        if not chosen_pm.get("business") and not report_dossier.get("_source") and report_dossier.get("pm_narrative"):
            chosen_pm["business"] = report_dossier["pm_narrative"]
        report = {**report, "pm": chosen_pm, "dossier": {}}
        memo = {}
    elif selected_key == "dossier":
        memo = {}
    selection = {
        "storage": "pm_memos" if selected_key == "saved_memo" else "research_reports",
        "revision_id": memo_parts.get("_revision_id") if selected_key == "saved_memo" else None,
        "saved_successful_research": bool(selected_key),
        "newer_attempt_incomplete": bool(selected_key == "saved_memo" and original_report and not successful_candidate(report_pm) and not successful_candidate(report_dossier)),
    }
    pm = report.get("pm") if isinstance(report.get("pm"), Mapping) else {}
    dossier = report.get("dossier") if isinstance(report.get("dossier"), Mapping) else {}
    bullets = dossier.get("bullets") if isinstance(dossier.get("bullets"), Mapping) else {}
    deep_dive = pm.get("deep_dive") if isinstance(pm.get("deep_dive"), Mapping) else {}

    def first(*values):
        return next((value for value in values if value not in (None, "", [], {})), None)

    def strings(value, limit=6):
        if not isinstance(value, (list, tuple)):
            return []
        return [str(item).strip() for item in value if str(item or "").strip()][:limit]

    # The dossier is generated after the compact PM snapshot. Prefer its
    # fields so a successful Claude dossier cannot be masked by an earlier
    # rules-backed compact fallback.
    thesis = first(bullets.get("thesis"), pm.get("thesis"), memo.get("thesis"))
    company_overview = first(
        (report.get("meta") or {}).get("long_business_summary") if isinstance(report.get("meta"), Mapping) else None,
        deep_dive.get("business"), pm.get("business"), memo.get("business"),
        dossier.get("pm_narrative"), memo.get("pm_narrative"), thesis,
    )
    generated_at = first(
        report.get("_worker_generated_at"), report.get("generated_at"),
        memo.get("_worker_generated_at"), memo.get("generated_at"), memo.get("updated_at"),
    )
    dossier_completed = "claude" in str(dossier.get("_source") or "").lower()
    source = first(dossier.get("_source") if dossier_completed else None, pm.get("_source"), memo.get("_source"), memo.get("source"), dossier.get("_source"))
    source_text = str(source or "").lower()
    legacy_fallback_text = " ".join(str(value or "") for value in (
        thesis, pm.get("risks"), memo.get("risks"), pm.get("valuation"), memo.get("valuation"),
    )).lower()
    rules_only = not dossier_completed and (
        any(marker in source_text for marker in ("rules fallback", "static", "identity guard"))
        or "claude pm research did not complete" in legacy_fallback_text
        or "valuation requires a successful pm memo refresh" in legacy_fallback_text
    )
    full_text = first(dossier.get("dossier"), report.get("dossier") if isinstance(report.get("dossier"), str) else None, memo.get("dossier"))
    has_ai_summary = bool(thesis) and not rules_only and "claude" in source_text
    provenance = "rules_only" if rules_only else ("claude" if has_ai_summary or dossier_completed else "unverified")
    generation_status = "incomplete" if rules_only else ("complete" if (has_ai_summary or dossier_completed) else "unverified")
    retry_required = rules_only or not bool(thesis)
    display_label = (
        "Rules-only snapshot — AI research incomplete" if rules_only
        else ("Claude research" if provenance == "claude" else "Research not verified")
    )
    quality = first(dossier.get("quality") if dossier_completed or not dossier.get("_source") else None, pm.get("quality"), memo.get("quality"), {})
    has_research = bool(company_overview or thesis)
    stale_reasons = []
    age_days = None
    if has_research:
        try:
            generated = datetime.fromisoformat(str(generated_at).replace("Z", "+00:00"))
            if generated.tzinfo is None:
                generated = generated.replace(tzinfo=timezone.utc)
            age_days = max(0, (datetime.now(timezone.utc) - generated.astimezone(timezone.utc)).days)
            if age_days >= 7:
                stale_reasons.append(f"Research is {age_days} days old.")
        except (TypeError, ValueError):
            stale_reasons.append("Research date is unavailable.")
        report_price = first(report.get("_market_price"), pm.get("_market_price"), memo.get("_market_price"))
        current_price = first(market.get("price"), market.get("last"))
        try:
            price_move = abs(float(current_price) / float(report_price) - 1) * 100
            if price_move >= 10:
                stale_reasons.append(f"Price has moved {price_move:.0f}% since this research was generated.")
        except (TypeError, ValueError, ZeroDivisionError):
            pass
        receipt = rule.get("decision_receipt") if isinstance(rule.get("decision_receipt"), Mapping) else {}
        current_action = first(receipt.get("action"), rule.get("action"))
        if report.get("_rule_action") and current_action and str(report.get("_rule_action")).lower() != str(current_action).lower():
            stale_reasons.append("The canonical decision changed after this research was generated.")
        profile = market.get("security_profile") if isinstance(market.get("security_profile"), Mapping) else {}
        if "_earnings_date" in report and report.get("_earnings_date") != profile.get("earnings_date") and (report.get("_earnings_date") or profile.get("earnings_date")):
            stale_reasons.append("The earnings calendar changed after this research was generated.")
        fingerprint_values = {
            key: profile.get(key) for key in
            ("debt_to_equity", "earnings_growth", "revenue_growth")
        }
        current_fingerprint = (
            hashlib.sha256(json.dumps(fingerprint_values, sort_keys=True, default=str).encode()).hexdigest()[:16]
            if any(value is not None for value in fingerprint_values.values()) else None
        )
        if report.get("_fundamentals_fingerprint") and current_fingerprint and report.get("_fundamentals_fingerprint") != current_fingerprint:
            stale_reasons.append("Fundamentals changed after this research was generated.")
    status = "unavailable" if not has_research else ("stale" if stale_reasons else "ready")
    blocked = status == "stale"
    result = {
        "status": status,
        "completeness": "rules_only" if rules_only else ("full_report" if full_text else ("summary_only" if thesis else "unavailable")),
        "full_report_available": bool(full_text) and not rules_only and not blocked,
        "provenance": provenance,
        "selection": selection,
        "generation_status": generation_status,
        "retry_required": retry_required or blocked,
        "display_label": display_label,
        "ticker": str(ticker or "").upper(),
        "company_name": first((report.get("meta") or {}).get("company_name") if isinstance(report.get("meta"), Mapping) else None, market.get("company_name")),
        "company_overview": None if blocked else company_overview,
        "thesis": None if blocked else thesis,
        # Once Claude completed a dossier, never splice rule-fallback prose into
        # missing dossier fields. Empty is more honest than a contradictory
        # hybrid memo that claims Claude did not complete.
        "drivers": [] if blocked else [item for item in strings(bullets.get("drivers") if dossier_completed else first(bullets.get("drivers"), pm.get("drivers"), memo.get("drivers"), [])) if not (rules_only and re.search(r"\b(discuss|do not write|the memo must|must explicitly)\b", item, re.I))],
        "risks": [] if blocked else strings(bullets.get("risks") if dossier_completed else first(bullets.get("risks"), pm.get("risks"), memo.get("risks"), [])),
        "valuation": None if blocked or rules_only else (bullets.get("valuation") if dossier_completed else first(bullets.get("valuation"), pm.get("valuation"), memo.get("valuation"))),
        "timing_watchpoint": None if blocked else (bullets.get("timing_watchpoint") if dossier_completed else first(bullets.get("timing_watchpoint"), pm.get("timing_watchpoint"), memo.get("timing_watchpoint"))),
        "deep_dive": {} if blocked or rules_only else {
            key: deep_dive.get(key) for key in (
                "expanded_thesis", "business", "variant_bull", "variant_bear", "variant_needs",
                "catalysts", "risk_scenarios", "valuation_context", "timing_watchpoint",
                "proof_points", "valuation_metrics", "must_be_true", "would_change_mind",
            ) if deep_dive.get(key) not in (None, "", [], {})
        },
        "decision_memo": None if blocked or rules_only else full_text,
        "technical_narrative": None if blocked else first(dossier.get("technical_narrative"), memo.get("technical_narrative")),
        "pm_narrative": None if blocked else first(dossier.get("pm_narrative"), memo.get("pm_narrative")),
        "quality": {} if blocked or rules_only else (dict(quality) if isinstance(quality, Mapping) else {}),
        "generated_at": generated_at,
        "age_days": age_days,
        "stale_reasons": stale_reasons,
        "content_blocked": blocked,
        "refresh_required": blocked or retry_required,
        # Provider exception text is retained internally, never leaked through
        # the public source label (it may contain request/account details).
        "source": "rules fallback" if rules_only else source,
    }
    import company_snapshot
    snapshot_facts = {}
    for origin, facts_source in (("report", report.get("meta")), ("market", market.get("security_profile"))):
        if isinstance(facts_source, Mapping):
            for key, value in facts_source.items():
                # Hosted worker quote metadata uses growth fractions; legacy
                # Streamlit report metadata used percent points. Never guess
                # which unit an unmarked historical report used.
                if origin == "report" and key in ("revenue_growth", "earnings_growth") and not report.get("_worker_generated_at"):
                    continue
                if value not in (None, "", [], {}):
                    snapshot_facts[key] = value
    if not snapshot_facts.get("company_name") and market.get("company_name"):
        snapshot_facts["company_name"] = market.get("company_name")
    result["company_snapshot"] = company_snapshot.build(
        ticker, facts=snapshot_facts, research=result,
        generated=dossier.get("company_snapshot") if dossier_completed else None,
        allowed=status == "ready" and provenance == "claude",
    )
    import claude_assessment
    selected = dossier.get("independent_assessment") or memo.get("independent_assessment") or pm.get("independent_assessment")
    result["claude_assessment"] = claude_assessment.display(selected,
        dossier.get("tactical_call") or memo.get("tactical_call") or pm.get("tactical_call"),
        rule_action=rule.get("action"), blocked=blocked or rules_only)
    if result["claude_assessment"].get("status") == "legacy":
        result["claude_assessment"]["generated_at"] = generated_at
    if missing_history.is_insufficient(rule):
        result.update(status="unavailable", completeness="unavailable", stale_reasons=[], content_blocked=False,
                      generated_at=None, age_days=None, retry_required=False, refresh_required=False,
                      company_overview=missing_history.company_overview(report["meta"]),
                      display_label=missing_history.RESEARCH_LABEL)
    return result


def attention_payload(events: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Return ordered, privacy-safe attention events for a client inbox."""
    safe_events = []
    allowed = ("event_id", "ticker", "kind", "priority", "title", "detail", "action")
    for event in events:
        safe_events.append({key: event.get(key) for key in allowed if key in event})
    priority_counts: dict[str, int] = {}
    kind_counts: dict[str, int] = {}
    tickers = []
    for event in safe_events:
        priority = str(event.get("priority") or "normal").lower()
        kind = str(event.get("kind") or "other").lower()
        priority_counts[priority] = priority_counts.get(priority, 0) + 1
        kind_counts[kind] = kind_counts.get(kind, 0) + 1
        ticker = str(event.get("ticker") or "").upper()
        if ticker and ticker not in tickers:
            tickers.append(ticker)
    urgent = sum(priority_counts.get(key, 0) for key in ("critical", "high"))
    workflow = {
        "status": "needs_attention" if urgent else ("review" if safe_events else "clear"),
        "headline": (
            f"{urgent} high-priority item{'s' if urgent != 1 else ''} need review."
            if urgent else (f"{len(safe_events)} item{'s' if len(safe_events) != 1 else ''} to review." if safe_events else "Nothing needs attention right now.")
        ),
        "total_items": len(safe_events),
        "urgent_items": urgent,
        "affected_tickers": tickers,
        "priority_counts": priority_counts,
        "event_type_counts": kind_counts,
        "next_step": "Review the highest-priority event first." if safe_events else "No action is required.",
    }
    return {
        "contract_version": PUBLIC_CONTRACT_VERSION,
        "meta": response_meta(),
        "events": safe_events,
        "count": len(safe_events),
        "daily_workflow_summary": workflow,
    }


REGIME_STALE_MINUTES = 4 * 60


def _computed_freshness(generated_at: Any, stored_freshness: Any, stale_after_minutes: int) -> str:
    """Recompute freshness from elapsed time instead of trusting a value written once at save time.

    A worker writes "fresh" the moment it saves a snapshot; that string never
    changes again, so a page reading it hours later still shows "fresh" no
    matter how old the data actually is. An explicit blocked/expired state
    from the snapshot itself is preserved rather than overridden, since that
    reflects a real data-quality problem the age check cannot see.
    """
    stored = str(stored_freshness or "").lower()
    if stored in {"blocked", "expired"}:
        return stored
    try:
        stamp = datetime.fromisoformat(str(generated_at).replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        age_minutes = (datetime.now(timezone.utc) - stamp).total_seconds() / 60.0
    except (TypeError, ValueError):
        return "stale" if stored == "stale" else "unknown"
    if age_minutes < -5:
        return "stale" if stored == "stale" else "unknown"
    return "stale" if age_minutes >= stale_after_minutes else "fresh"


def regime_payload(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """Package the saved canonical regime without recomputing it in the client."""
    allowed = (
        "schema_version",
        "snapshot_id",
        "why_today_source",
        "day",
        "portfolio_stance",
        "score",
        "reasons",
        "score_explanation",
        "assets",
        "macro",
        "macro_rule_audit",
        "news",
        "news_errors",
        "daily_context",
        "briefing_editorial",
        "economic_calendar",
        "calendar_coverage",
        "briefing_evidence_checked_at",
        "signals",
        "errors",
        "source",
        "opportunity_action",
        "opportunity_label",
        "entry_timing",
        "change_label",
        "change_detail",
        "why_today",
        "market_highlights",
        "drivers",
        "risks",
        "watch_triggers",
        "forward_watch",
        "crypto_regime",
        "data_trust",
    )
    safe = {key: snapshot.get(key) for key in allowed if key in snapshot}
    safe["news"] = _top_contract_news(snapshot.get("news"), limit=5)
    context = snapshot.get("daily_context") or {}
    if context.get("dc_stories"):
        import market_briefing_research
        accepted = [story for story in context["dc_stories"] if market_briefing_research.valid_story(story, snapshot)]
        if len(accepted) != len(context["dc_stories"]):
            safe["daily_context"] = dict(context, dc_stories=accepted,
                dc_summary=" ".join(story.get("what_happened", "") for story in accepted), dc_developments=[])
            accepted_urls = {story.get("url") for story in accepted}
            safe["news"] = [story for story in safe["news"] if story.get("url") in accepted_urls]
            safe["briefing_editorial"] = {"status":"source_validation_failed", "note":"Some daily research was withheld because source/date checks failed."}

    generated_at = str(snapshot.get("generated_at") or "") or None
    freshness = _computed_freshness(generated_at, snapshot.get("freshness"), REGIME_STALE_MINUTES)
    return {
        "contract_version": PUBLIC_CONTRACT_VERSION,
        "meta": response_meta(
            generated_at=generated_at,
            engine_version=str(snapshot.get("engine_version") or "unknown"),
            data_as_of=str(snapshot.get("data_as_of") or "") or None,
            freshness=freshness,
            refresh_url="/v1/regime/requests",
        ),
        "regime": safe,
    }


def _top_contract_news(value: Any, *, limit: int = 5) -> list[dict[str, Any]]:
    """Defensively collapse old saved news snapshots at the API boundary."""
    rows = [dict(row) for row in value or [] if isinstance(row, Mapping) and row.get("title")]
    # The researched slate is one shared, already ordered editorial object.
    # Preserve it exactly for app/email content parity; never rerank it here.
    if rows and all(row.get("research_source") == "daily_context" for row in rows):
        return rows[:limit]
    stopwords = {"the", "and", "for", "from", "with", "after", "amid", "into", "says", "new", "update", "updates"}

    def tokens(title: Any) -> set[str]:
        clean = str(title or "").lower().replace("federal reserve", "fed").replace("global assets", "markets")
        clean = re.sub(r"\s+-\s+[^-]{2,60}$", "", clean)
        return {token for token in re.findall(r"[a-z0-9]+", clean) if len(token) > 2 and token not in stopwords}

    selected = []
    category_counts: dict[str, int] = {}
    crypto_count = 0
    rows.sort(key=lambda row: (row.get("impact_score") or 0, row.get("published_at") or ""), reverse=True)
    for row in rows:
        title = str(row.get("title") or "").strip()
        source = str(row.get("source") or "").strip()
        if (
            not market_news.is_us_or_global_market_story(row)
            or re.match(r"^(how|what|why|who|watch|is|are|buy|sell)\b", title, re.I)
            or re.search(r":\s*what\b", title, re.I)
            or re.search(r"\b(may|could|outlook)\b|lessons from history", title, re.I)
            or ".." in title
            or (source and not source.isascii())
        ):
            continue
        row_tokens = tokens(row.get("title"))
        duplicate = False
        for prior in selected:
            prior_tokens = tokens(prior.get("title"))
            shared = len(row_tokens & prior_tokens)
            same_category = row.get("category") == prior.get("category")
            if row_tokens and prior_tokens and shared >= 4 and (
                shared / min(len(row_tokens), len(prior_tokens)) >= 0.42
                or shared / len(row_tokens | prior_tokens) >= 0.34
                or same_category
            ):
                duplicate = True
                break
        if duplicate:
            continue
        category = str(row.get("category") or "other")
        category_limit = 1 if category == "crypto_policy" else 2
        if category_counts.get(category, 0) >= category_limit:
            continue
        if category.startswith("crypto") and crypto_count >= 2:
            continue
        selected.append(row)
        category_counts[category] = category_counts.get(category, 0) + 1
        if category.startswith("crypto"):
            crypto_count += 1
        if len(selected) >= max(1, int(limit)):
            break
    return selected


WATCHLIST_SORTABLE_COLUMNS = (
    {"key": "ticker", "label": "Ticker", "type": "text", "default_direction": "asc"},
    {"key": "company_name", "label": "Company", "type": "text", "default_direction": "asc"},
    {"key": "action", "label": "Action", "type": "action", "default_direction": "desc"},
    {"key": "price", "label": "Price", "type": "currency", "default_direction": "desc"},
    {"key": "change_pct", "label": "Daily change", "type": "percentage", "default_direction": "desc"},
    {"key": "position_quantity", "label": "Position", "type": "number", "default_direction": "desc"},
    {"key": "position_value", "label": "Position value", "type": "currency", "default_direction": "desc"},
    {"key": "setup_score", "label": "Setup score", "type": "number", "default_direction": "desc"},
    {"key": "confidence", "label": "Confidence", "type": "confidence", "default_direction": "desc"},
    {"key": "reward_risk", "label": "Reward / risk", "type": "number", "default_direction": "desc"},
    {"key": "attention_priority", "label": "Priority", "type": "priority", "default_direction": "desc"},
    {"key": "trigger_price", "label": "Entry trigger", "type": "currency", "default_direction": "desc"},
    {"key": "invalidation_price", "label": "Invalidation", "type": "currency", "default_direction": "desc"},
    {"key": "earnings_date", "label": "Earnings", "type": "date", "default_direction": "asc"},
    {"key": "updated_at", "label": "Last updated", "type": "datetime", "default_direction": "desc"},
)
WATCHLIST_SORT_KEYS = {column["key"] for column in WATCHLIST_SORTABLE_COLUMNS}
_ACTION_SORT = {"avoid": 0, "hold_off": 1, "watch": 2, "accumulate": 3, "enter": 4, "enter_now": 4}
_CONFIDENCE_SORT = {"low": 1, "medium": 2, "moderate": 2, "high": 3}
_PRIORITY_SORT = {"low": 1, "medium": 2, "high": 3, "critical": 4}


def _watchlist_sort_value(item: Mapping[str, Any], key: str):
    value = item.get(key)
    if value in (None, ""):
        return None
    if key == "action":
        return _ACTION_SORT.get(str(value).lower(), -1)
    if key == "confidence":
        label = str(value).split("·", 1)[0].strip().lower()
        return _CONFIDENCE_SORT.get(label, -1)
    if key == "attention_priority":
        return _PRIORITY_SORT.get(str(value).lower(), 0)
    if isinstance(value, str):
        return value.casefold()
    return value


def _sort_watchlist_group(rows: list[dict[str, Any]], sort_by: str | None, direction: str) -> list[dict[str, Any]]:
    if not sort_by:
        return sorted(rows, key=lambda row: (row.get("attention_rank", 99), row.get("watchlist_index", 0)))
    present = [row for row in rows if _watchlist_sort_value(row, sort_by) is not None]
    missing = [row for row in rows if _watchlist_sort_value(row, sort_by) is None]
    present.sort(key=lambda row: _watchlist_sort_value(row, sort_by), reverse=direction == "desc")
    return present + missing


def watchlist_payload(
    items: Iterable[Mapping[str, Any]],
    *,
    events: Iterable[Mapping[str, Any]] = (),
    sort_by: str | None = None,
    direction: str = "default",
) -> dict[str, Any]:
    """Return one deduplicated, prioritized, sortable daily decision table."""
    allowed = (
        "ticker",
        "company_name",
        "price",
        "change_pct",
        "action",
        "confidence",
        "trigger_price",
        "invalidation_price",
        "setup_score",
        "reward_risk",
        "earnings_date",
        "updated_at",
        "owned",
        "position_quantity",
        "position_value",
        "attention_priority",
        "data_trust",
        "history",
    )
    event_fields = ("event_id", "kind", "priority", "title", "detail", "action")
    events_by_ticker: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        ticker = str(event.get("ticker") or "").upper()
        if not ticker or ticker == "ENGINE":
            continue
        safe_event = {key: event.get(key) for key in event_fields if key in event}
        events_by_ticker.setdefault(ticker, []).append(safe_event)
    for ticker_events in events_by_ticker.values():
        ticker_events.sort(
            key=lambda event: -_PRIORITY_SORT.get(str(event.get("priority") or "").lower(), 0)
        )

    safe_items = []
    for index, item in enumerate(items):
        row = {key: item.get(key) for key in allowed if key in item}
        ticker = str(row.get("ticker") or "").upper()
        ticker_events = events_by_ticker.get(ticker, [])
        top_event = ticker_events[0] if ticker_events else None
        priority = str((top_event or {}).get("priority") or "").lower() or None
        row.update({
            "ticker": ticker,
            "watchlist_index": index,
            "needs_attention": bool(top_event),
            "attention_priority": priority,
            "attention_rank": 4 - _PRIORITY_SORT.get(priority or "", 0) if top_event else 99,
            "attention_reason": (top_event or {}).get("title"),
            "attention_detail": (top_event or {}).get("detail"),
            "attention_kind": (top_event or {}).get("kind"),
            "attention_events": ticker_events,
        })
        safe_items.append(row)

    sort_by = sort_by if sort_by in WATCHLIST_SORT_KEYS else None
    direction = direction.lower() if str(direction).lower() in {"asc", "desc"} else "default"
    attention_rows = [row for row in safe_items if row["needs_attention"]]
    ordinary_rows = [row for row in safe_items if not row["needs_attention"]]
    attention_rows = _sort_watchlist_group(attention_rows, sort_by, direction)
    ordinary_rows = _sort_watchlist_group(ordinary_rows, sort_by, direction)
    safe_items = attention_rows + ordinary_rows
    freshness_values = [str((item.get("data_trust") or {}).get("freshness") or "unknown").lower() for item in safe_items]
    aggregate_freshness = "stale" if any(value in {"stale", "blocked", "expired"} for value in freshness_values) else ("fresh" if freshness_values and all(value in {"fresh", "live", "trusted"} for value in freshness_values) else "unknown")
    return {
        "contract_version": PUBLIC_CONTRACT_VERSION,
        "meta": response_meta(freshness=aggregate_freshness),
        "items": safe_items,
        "count": len(safe_items),
        "summary": {
            "needs_attention": len(attention_rows),
            "watchlist": len(safe_items),
            "headline": f"{len(attention_rows)} need attention · {len(safe_items)} on watchlist",
        },
        "groups": [
            {"key": "needs_attention", "label": "Needs attention", "start": 0, "count": len(attention_rows), "pinned": True},
            {"key": "watchlist", "label": "Watchlist", "start": len(attention_rows), "count": len(ordinary_rows), "pinned": False},
        ],
        "sortable_columns": [dict(column) for column in WATCHLIST_SORTABLE_COLUMNS],
        "sort": {
            "by": sort_by,
            "direction": direction,
            "missing_values": "last",
            "pinned_group_preserved": True,
            "cycle": ["desc", "asc", "default"],
        },
    }


def user_workspace_payload(state: Mapping[str, Any]) -> dict[str, Any]:
    """Return only frontend-owned private state after server-side auth/RLS checks."""
    allowed = (
        "watchlist",
        "holdings",
        "notes",
        "position_notes",
        "settings",
        "notification_preferences",
        "account_size",
        "risk_per_trade",
        "max_position_pct",
        "position_decisions",
        "portfolio_risk_summary",
    )
    return {
        "contract_version": PUBLIC_CONTRACT_VERSION,
        "meta": response_meta(),
        "workspace": {key: state.get(key) for key in allowed if key in state},
    }
