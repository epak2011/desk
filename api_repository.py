"""Database-facing application service for the standalone frontend API."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from typing import Any, Iterable

import attention_engine
import backend_layer
import portfolio_context
import public_contract
import macro_reconciliation
import user_state_store
import research_reliability
from rules_updates import engine_updates_payload


TICKER_PATTERN = re.compile(r"^[A-Z0-9.-]{1,15}$")
WORKSPACE_FIELDS = {
    "watchlist",
    "holdings",
    "notes",
    "position_notes",
    "settings",
    "notification_preferences",
    "idea_discovery_runs",
    "account_size",
    "risk_per_trade",
    "max_position_pct",
}


class NotFoundError(LookupError):
    pass


class ConflictError(RuntimeError):
    pass


def normalize_ticker(value: str) -> str:
    ticker = str(value or "").upper().strip()
    if not TICKER_PATTERN.fullmatch(ticker):
        raise ValueError("Ticker is invalid or unsupported.")
    return ticker


def _revision(state: dict[str, Any]) -> str:
    public_state = {key: value for key, value in state.items() if key != "_revision"}
    encoded = json.dumps(public_state, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


def _maybe_import_legacy_owner_state(cur, user_id: str, state: dict[str, Any]) -> dict[str, Any]:
    """One-time merge of the pre-auth single-user kv_store row into the owner's account.

    Streamlit's load_store() has run this for years, but only when the owner
    actually opens Streamlit — the API never did, so an owner who used Lovable
    first (or exclusively) would see an empty workspace even though their real
    holdings/watchlist/notes were sitting in the legacy kv_store row the whole
    time. Running the same check here closes that gap regardless of which
    frontend the owner happens to open. Safe to call on every load: once
    legacy_owner_imported_at is set, owner_claim_allowed returns False and this
    is a no-op. Any failure here (e.g. kv_store not provisioned yet) is
    swallowed so a workspace read never breaks on it.
    """
    owner_email = os.environ.get("TRADING_DESK_OWNER_EMAIL", "").strip()
    if not owner_email or state.get("legacy_owner_imported_at"):
        return state
    try:
        cur.execute("SELECT email FROM auth.users WHERE id = %s::uuid", (user_id,))
        row = cur.fetchone()
        identity_email = str(row[0] if row else "")
        if not user_state_store.owner_claim_allowed(identity_email, owner_email, state):
            return state
        cur.execute("SELECT value FROM kv_store WHERE key = 'default'")
        legacy_row = cur.fetchone()
        legacy_store = legacy_row[0] if legacy_row and isinstance(legacy_row[0], dict) else {}
        merged = user_state_store.merge_owner_legacy_state(legacy_store, state)
        merged["onboarding_complete"] = True
        merged["legacy_owner_imported_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        user_state_store.save(cur, user_id, merged)
        return merged
    except Exception:
        return state


def _workspace_state(user_id: str) -> dict[str, Any]:
    with backend_layer.db_connection() as conn:
        with conn.cursor() as cur:
            state = user_state_store.load(cur, user_id) or {}
            state = dict(state) if isinstance(state, dict) else {}
            state = _maybe_import_legacy_owner_state(cur, user_id, state)
    state["_revision"] = str(state.get("_revision") or _revision(state))
    return state


def health() -> dict[str, Any]:
    return {
        "status": "ok" if backend_layer.has_database() else "degraded",
        "contract_version": public_contract.PUBLIC_CONTRACT_VERSION,
        "engine_version": "saved-canonical-output",
        "deployment_revision": str(os.environ.get("RENDER_GIT_COMMIT") or "local")[:12],
    }


def app_manifest() -> dict[str, Any]:
    return public_contract.app_manifest_payload()


def decision(ticker: str) -> dict[str, Any]:
    ticker = normalize_ticker(ticker)
    rule = (backend_layer.read_json_table("rule_outputs", ticker) or {}).get(ticker) or {}
    if not rule:
        raise NotFoundError(f"No saved decision is available for {ticker}.")
    receipt = rule.get("decision_receipt") if isinstance(rule.get("decision_receipt"), dict) else {}
    if not receipt:
        raise NotFoundError(f"No canonical decision receipt is available for {ticker}.")
    report = (backend_layer.read_json_table("research_reports", ticker) or {}).get(ticker) or {}
    memo = (backend_layer.read_json_table("pm_memos", ticker) or {}).get(ticker) or {}
    market = (backend_layer.read_json_table("market_snapshots", ticker) or {}).get(ticker) or {}
    research = public_contract.research_payload(ticker, report=report, memo=memo, market=market, rule=rule)
    security_profile = public_contract.security_profile_payload(ticker, report=report, market=market)
    analyze_page = public_contract.analyze_page_payload(
        ticker, rule=rule, market=market, report=report, memo=memo, research=research,
    )
    return public_contract.decision_payload(
        receipt, research=research, security_profile=security_profile, analyze_page=analyze_page,
    )


def position_assessment(ticker: str, user_id: str) -> dict[str, Any]:
    """Private saved-holding read; never attach position details to public decisions."""
    from position_management import position_management_read
    ticker = normalize_ticker(ticker)
    workspace_state = _workspace_state(user_id)
    holdings = workspace_state.get("holdings") or {}
    holding = holdings.get(ticker)
    result = {"contract_version": 2, "ticker": ticker, "scope": "existing_long_position",
              "status": "needs_position", "assessment": None, "calendar_sale": False}
    if not isinstance(holding, dict):
        return result
    rule = (backend_layer.read_json_table("rule_outputs", ticker) or {}).get(ticker) or {}
    market = (backend_layer.read_json_table("market_snapshots", ticker) or {}).get(ticker) or {}
    receipt = rule.get("decision_receipt") or {}
    trust = receipt.get("data_trust") or {}
    if not receipt or trust.get("executable") is False or trust.get("freshness") in {"stale", "expired"}:
        result["status"] = "refresh_required"
        return result
    snapshot = receipt.get("input_snapshot") or {}
    inputs = snapshot.get("inputs") or {}
    try:
        issued = datetime.fromisoformat(str(receipt.get("captured_at") or "").replace("Z", "+00:00"))
        age = (datetime.now(timezone.utc) - issued).total_seconds()
    except (ValueError, TypeError):
        age = -1
    if not 0 <= age <= 96 * 3600:
        result["status"] = "refresh_required"
        return result
    state = {**market, **rule, **{k: v for k, v in inputs.items() if v is not None}}
    state["action"] = receipt.get("action") or rule.get("action")
    state["price"] = receipt.get("price") or state.get("price")
    required = ("price", "ma50", "ma200")
    from position_policy import finite_number
    if any(finite_number(state.get(key)) is None or finite_number(state.get(key)) <= 0 for key in required):
        result["status"] = "refresh_required"
        return result
    read = position_management_read(holding, state)
    result.update(status="ready" if read else "needs_position", assessment=read,
                  generated_at=receipt.get("captured_at"), entry_action=state["action"],
                  missing_inputs=[key for key in ("stop_price", "target1_price") if
                                  finite_number(holding.get(key)) is None])
    return result


def request_research(ticker: str, user_id: str) -> dict[str, Any]:
    """Queue a worker-generated report, preserving saved research meanwhile.

    This endpoint represents an explicit refresh request.  Returning ``ready``
    merely because an older report exists made the UI's Refresh button a no-op.
    Clients continue reading the saved decision while the queued replacement is
    generated, so there is no need to suppress the refresh.
    """
    ticker = normalize_ticker(ticker)
    job_id = backend_layer.enqueue_job(
        "full_report", ticker=ticker, payload={"source": "frontend_api"}, priority=10,
        requested_by=f"api:{user_id}", dedupe_active=False,
    )
    if not job_id:
        raise RuntimeError("The research request could not be queued.")
    return {"status": "queued", "ticker": ticker, "request_id": job_id,
            "poll_url": f"/v1/analysis-requests/{job_id}"}


def _decision_is_current(ticker: str, receipt: dict[str, Any]) -> bool:
    """Reuse a saved decision only while it is current for the market session."""
    import market_freshness
    issued = market_freshness.parse_timestamp(receipt.get("captured_at"))
    if issued is None or issued.tzinfo is None or issued > datetime.now(timezone.utc):
        return False
    return bool(market_freshness.snapshot_freshness(ticker, issued)["fresh"])


def request_decision(ticker: str, user_id: str) -> dict[str, Any]:
    """Return a saved decision immediately or queue canonical analysis work."""
    ticker = normalize_ticker(ticker)
    try:
        payload = decision(ticker)
    except NotFoundError:
        payload = None
    if payload and _decision_is_current(ticker, payload.get("decision") or {}):
        return {
            "status": "ready",
            "ticker": ticker,
            "decision": payload,
            "poll_url": f"/v1/decisions/{ticker}",
        }
    job_id = backend_layer.enqueue_job(
        "market_snapshot",
        ticker=ticker,
        priority=20,
        requested_by=f"api:{user_id}",
        dedupe_active=False,
    )
    if not job_id:
        raise RuntimeError("The analysis request could not be queued.")
    return {
        "status": "queued",
        "ticker": ticker,
        "request_id": job_id,
        "poll_url": f"/v1/analysis-requests/{job_id}",
    }


def analysis_request(job_id: str, user_id: str) -> dict[str, Any]:
    job = backend_layer.get_job(job_id)
    if not job or job.get("requested_by") != f"api:{user_id}" or job.get("job_type") not in {"market_snapshot", "full_report"}:
        raise NotFoundError("Analysis request was not found.")
    ticker = normalize_ticker(job.get("ticker"))
    status = str(job.get("status") or "queued").lower()
    response = {
        "status": status,
        "ticker": ticker,
        "request_id": str(job["id"]),
        "poll_url": f"/v1/analysis-requests/{job['id']}",
    }
    if status == "succeeded":
        try:
            response["decision"] = decision(ticker)
            response["status"] = "ready"
            if job.get("job_type") == "full_report":
                research = response["decision"].get("research") or {}
                if research.get("generation_status") == "incomplete" or not research.get("full_report_available"):
                    response["status"] = "failed"
                    response["message"] = "AI research did not complete. The previous saved analysis is preserved; retry research."
        except NotFoundError:
            response["status"] = "failed"
            response["message"] = "Analysis finished without producing a canonical decision."
    elif status in {"failed", "cancelled"}:
        response["message"] = "Analysis could not be completed. Please try again."
        diagnostics = (job.get("result") or {}).get("research_diagnostics") or {}
        if diagnostics.get("error_code") == "provider_quota":
            response["error_code"] = "provider_quota"
            response["message"] = "AI research is blocked by the provider API usage limit. Existing saved research is unchanged."
            reset = diagnostics.get("retry_after")
            try:
                response["retry_after"] = datetime.fromisoformat(str(reset)).isoformat() if reset else None
            except ValueError:
                pass
    return response


def regime() -> dict[str, Any]:
    rows = backend_layer.read_json_table("market_regime_daily", limit=1)
    if not rows:
        raise NotFoundError("No saved market regime is available.")
    snapshot = next(iter(rows.values()))
    # Add read-only comparison to older saved snapshots without rewriting them.
    # Missing dated observations remain UNKNOWN; never infer from daily history.
    snapshot = dict(snapshot)
    snapshot.setdefault("macro_rule_audit", macro_reconciliation.for_snapshot(snapshot))
    import market_outlook_explanation
    snapshot.pop("score_explanation", None)
    explanation = market_outlook_explanation.for_snapshot(snapshot)
    if explanation:
        snapshot["score_explanation"] = explanation
    if "crypto_regime" in snapshot:
        snapshot["crypto_regime"] = market_outlook_explanation.label_estimated_dominance(snapshot["crypto_regime"])
    return public_contract.regime_payload(snapshot)


def request_regime(user_id: str) -> dict[str, Any]:
    """Queue one canonical regime refresh; authentication prevents public abuse."""
    job_id = backend_layer.enqueue_job(
        "market_regime_daily", payload={"source": "frontend_api"}, priority=20,
        requested_by=f"api:{user_id}", dedupe_active=True,
    )
    if not job_id:
        raise RuntimeError("The market refresh could not be queued.")
    return {"status": "queued", "request_id": job_id, "poll_url": f"/v1/regime-requests/{job_id}"}


def regime_request(job_id: str, user_id: str) -> dict[str, Any]:
    job = backend_layer.get_job(job_id)
    # Regime refreshes are deduplicated across requesters and carry only public market data.
    if not job or job.get("job_type") != "market_regime_daily":
        raise NotFoundError("Market refresh request was not found.")
    status = str(job.get("status") or "queued").lower()
    result = {"status": status, "request_id": str(job["id"]), "poll_url": f"/v1/regime-requests/{job_id}"}
    if status == "succeeded":
        result.update({"status": "ready", "regime": regime()})
    elif status in {"failed", "cancelled"}:
        result["message"] = "The market refresh could not be completed. Please try again."
    return result


def workspace(user_id: str) -> dict[str, Any]:
    state = _workspace_state(user_id)
    payload = public_contract.user_workspace_payload(state)
    payload["workspace"]["revision"] = state["_revision"]
    return payload


NOTIFICATION_FLAGS = ("delivery_enabled", "daily_digest", "high_priority", "market_briefing")


def _validated_notification_preferences(user_id: str, preferences: Any) -> dict[str, Any]:
    """Delivery queries read these values for every user, so reject malformed input."""
    if not isinstance(preferences, dict):
        raise ValueError("Notification preferences must be an object.")
    clean = dict(preferences)
    for flag in NOTIFICATION_FLAGS:
        if flag in clean and not isinstance(clean[flag], bool):
            raise ValueError(f"Notification preference {flag} must be true or false.")
    email = clean.get("email", "")
    if email is None:
        email = ""
    if not isinstance(email, str):
        raise ValueError("Notification email must be text.")
    email = email.strip().lower()
    if "email" in clean:
        clean["email"] = email
    if clean.get("delivery_enabled") and (not email or backend_layer.verified_email_account(email) != str(user_id)):
        raise ValueError("Email delivery requires the verified address on this account.")
    return clean


def patch_workspace(user_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    patch = patch if isinstance(patch, dict) else {}
    state = _workspace_state(user_id)
    supplied_revision = str(patch.get("revision") or "").strip()
    if supplied_revision and supplied_revision != state["_revision"]:
        raise ConflictError("Workspace changed since it was last loaded.")
    updated = dict(state)
    updated.pop("_revision", None)
    for key in WORKSPACE_FIELDS:
        if key in patch:
            updated[key] = patch[key]
    if "notification_preferences" in patch:
        updated["notification_preferences"] = _validated_notification_preferences(user_id, patch["notification_preferences"])
    updated["_revision"] = _revision(updated)
    with backend_layer.db_connection() as conn:
        with conn.cursor() as cur:
            user_state_store.save(cur, user_id, updated)
    return workspace(user_id)


def _holding_quantity(holding: Any):
    value = holding
    if isinstance(holding, dict):
        value = next((holding.get(key) for key in ("shares", "quantity", "qty", "units") if holding.get(key) is not None), None)
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _position_value(quantity: Any, price: Any):
    try:
        return float(quantity) * float(price) if quantity is not None and price is not None else None
    except (TypeError, ValueError):
        return None


def _watchlist_items(
    tickers: Iterable[str],
    *,
    holdings: dict[str, Any] | None = None,
    rule_rows: dict[str, Any] | None = None,
    market_rows: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    clean = [normalize_ticker(ticker) for ticker in tickers]
    rule_rows = rule_rows if rule_rows is not None else backend_layer.read_json_table_many("rule_outputs", clean)
    market_rows = market_rows if market_rows is not None else backend_layer.read_json_table_many("market_snapshots", clean)
    items = []
    for ticker in clean:
        rule = rule_rows.get(ticker) or {}
        market = market_rows.get(ticker) or {}
        receipt = rule.get("decision_receipt") if isinstance(rule.get("decision_receipt"), dict) else {}
        trigger = receipt.get("trigger") if isinstance(receipt.get("trigger"), dict) else {}
        invalidation = receipt.get("invalidation") if isinstance(receipt.get("invalidation"), dict) else {}
        profile = market.get("security_profile") if isinstance(market.get("security_profile"), dict) else {}
        price = market.get("price") or market.get("last") or receipt.get("price")
        quantity = _holding_quantity((holdings or {}).get(ticker))
        items.append({
            "ticker": ticker,
            "company_name": market.get("company_name") or rule.get("company_name"),
            "price": price,
            "change_pct": market.get("change_pct"),
            "action": receipt.get("action") or rule.get("action"),
            "confidence": receipt.get("confidence") or rule.get("decision_confidence"),
            "trigger_price": trigger.get("price"),
            "invalidation_price": invalidation.get("price"),
            "setup_score": receipt.get("setup_score") or rule.get("setup_score"),
            "reward_risk": rule.get("reward_risk"),
            "earnings_date": profile.get("earnings_date") or rule.get("earnings_date"),
            "updated_at": market.get("updated_at") or market.get("ts") or receipt.get("captured_at"),
            "owned": ticker in (holdings or {}),
            "position_quantity": quantity,
            "position_value": _position_value(quantity, price),
            "data_trust": receipt.get("data_trust") or rule.get("data_trust") or {},
        })
    return items


def watchlist(user_id: str, *, sort_by: str | None = None, direction: str = "default") -> dict[str, Any]:
    state = _workspace_state(user_id)
    tickers = [normalize_ticker(item) for item in state.get("watchlist", []) if str(item or "").strip()]
    holdings = state.get("holdings") if isinstance(state.get("holdings"), dict) else {}
    rules = backend_layer.read_json_table_many("rule_outputs", tickers)
    markets = backend_layer.read_json_table_many("market_snapshots", tickers)
    events = _attention_events(tickers, rules=rules, markets=markets, holdings=holdings)
    return public_contract.watchlist_payload(
        _watchlist_items(tickers, holdings=holdings, rule_rows=rules, market_rows=markets),
        events=events,
        sort_by=sort_by,
        direction=direction,
    )


def set_watchlist_ticker(user_id: str, ticker: str, *, present: bool) -> dict[str, Any]:
    ticker = normalize_ticker(ticker)
    state = _workspace_state(user_id)
    tickers = [normalize_ticker(item) for item in state.get("watchlist", []) if str(item or "").strip()]
    if present and ticker not in tickers:
        tickers.append(ticker)
    if not present:
        tickers = [item for item in tickers if item != ticker]
    patch_workspace(user_id, {"watchlist": tickers, "revision": state["_revision"]})
    if present:
        backend_layer.sync_watchlist_assets([ticker])
    return watchlist(user_id)


def _utc_stamp(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def _attention_events(
    tickers: Iterable[str],
    *,
    rules: dict[str, Any],
    markets: dict[str, Any],
    holdings: dict[str, Any],
) -> list[dict[str, Any]]:
    rows = []
    for ticker in tickers:
        rule = rules.get(ticker) or {}
        market = markets.get(ticker) or {}
        receipt = rule.get("decision_receipt") if isinstance(rule.get("decision_receipt"), dict) else {}
        invalidation = receipt.get("invalidation") if isinstance(receipt.get("invalidation"), dict) else {}
        monitor = rule.get("trigger_monitor") if isinstance(rule.get("trigger_monitor"), dict) else {}
        trigger = rule.get("trigger") if isinstance(rule.get("trigger"), dict) else {}
        if not monitor and (rule.get("trigger_fired") or trigger.get("fired")):
            monitor = {"status": "fired", "detail": rule.get("trigger_fired_reason") or trigger.get("fired_reason"),
                       "sessions_ago": trigger.get("sessions_ago")}
        now = datetime.now(timezone.utc)
        issued = _utc_stamp(receipt.get("captured_at"))
        age_days = (now - issued).total_seconds() / 86400 if issued else None
        trust = receipt.get("data_trust") or {}
        profile = market.get("security_profile") if isinstance(market.get("security_profile"), dict) else {}
        earnings = _utc_stamp(profile.get("earnings_date"))
        earnings_days = rule.get("earnings_days")
        if earnings_days is None and earnings is not None:
            earnings_days = (earnings.date() - now.date()).days
        rows.append({
            "ticker": ticker,
            "receipt_age_days": age_days,
            "action": receipt.get("action") or rule.get("action"),
            "price": market.get("price") or market.get("last") or receipt.get("price"),
            "invalidation_price": invalidation.get("price"),
            "receipt": receipt,
            "market_fresh": attention_engine.price_data_usable(
                trust, market_fresh=age_days is not None and 0 <= age_days <= 4,
            ),
            "trigger_status": monitor.get("status"),
            "trigger_detail": monitor.get("detail") or (receipt.get("trigger") or {}).get("text"),
            "distance_pct": monitor.get("distance_pct"),
            "trigger_sessions_ago": rule.get("trigger_sessions_ago", monitor.get("sessions_ago")),
            "earnings_days": earnings_days,
        })
    events = attention_engine.build_attention_events(rows, holdings=holdings.keys())
    return [{**event, "event_id": event.get("event_id") or event.get("id")} for event in events]


def attention(user_id: str) -> dict[str, Any]:
    state = _workspace_state(user_id)
    tickers = [normalize_ticker(item) for item in state.get("watchlist", []) if str(item or "").strip()]
    rules = backend_layer.read_json_table_many("rule_outputs", tickers)
    markets = backend_layer.read_json_table_many("market_snapshots", tickers)
    holdings = state.get("holdings") if isinstance(state.get("holdings"), dict) else {}
    normalized = _attention_events(tickers, rules=rules, markets=markets, holdings=holdings)
    return public_contract.attention_payload(normalized)


def _pf_number(value, default=None):
    try:
        return default if value is None else float(value)
    except (TypeError, ValueError):
        return default


def portfolio(user_id: str) -> dict[str, Any]:
    state = _workspace_state(user_id)
    holdings = state.get("holdings") if isinstance(state.get("holdings"), dict) else {}
    settings = state.get("settings") if isinstance(state.get("settings"), dict) else {}
    tickers = [normalize_ticker(item) for item in holdings.keys() if str(item or "").strip()]
    markets = backend_layer.read_json_table_many("market_snapshots", tickers)
    rules = backend_layer.read_json_table_many("rule_outputs", tickers)

    prices: dict[str, Any] = {}
    sectors: dict[str, Any] = {}
    for ticker in tickers:
        market = markets.get(ticker) or {}
        prices[ticker] = market.get("price") or market.get("last")
        sectors[ticker] = (market.get("security_profile") or {}).get("sector") or "Unknown"

    account_size = _pf_number(state.get("account_size"), _pf_number(settings.get("account_size"), 100000))
    risk_per_trade = _pf_number(state.get("risk_per_trade"), _pf_number(settings.get("risk_per_trade"), 0.01))
    max_position_pct = _pf_number(state.get("max_position_pct"), _pf_number(settings.get("max_position_pct"), 0.25))
    settings = {
        **settings,
        "account_size": account_size,
        "risk_per_trade": risk_per_trade,
        "max_position_pct": max_position_pct,
    }

    position_decisions = []
    sector_exposure: dict[str, float] = {}
    concentration_flags = []
    for ticker in tickers:
        rule = rules.get(ticker) or {}
        receipt = rule.get("decision_receipt") if isinstance(rule.get("decision_receipt"), dict) else {}
        invalidation = receipt.get("invalidation") if isinstance(receipt.get("invalidation"), dict) else {}
        ticker_state = {
            "action": receipt.get("action"),
            "entry_size": receipt.get("entry_size"),
            "entry": receipt.get("price"),
            "price": receipt.get("price"),
            "stop": invalidation.get("price"),
        }
        recommendation = portfolio_context.portfolio_recommendation(
            ticker,
            ticker_state,
            holdings,
            prices,
            sectors,
            account_size=account_size,
            risk_per_trade=risk_per_trade,
            max_position_pct=max_position_pct,
        )
        position_decisions.append({"ticker": ticker, **recommendation})
        if recommendation.get("concentration_flag"):
            concentration_flags.append(ticker)
        sector_exposure[recommendation.get("sector", "Unknown")] = recommendation.get("sector_weight_pct", 0)

    position_values = {}
    for ticker in tickers:
        holding = holdings.get(ticker) if isinstance(holdings.get(ticker), dict) else {}
        shares = _pf_number(holding.get("shares"), 0) or 0
        price = _pf_number(prices.get(ticker), _pf_number(holding.get("entry_price")) or _pf_number(holding.get("average_cost"), 0)) or 0
        position_values[ticker] = max(0.0, shares * price)
    gross_value = sum(position_values.values())
    largest_positions = sorted(
        ({
            "ticker": ticker, "value": round(value, 2),
            "weight_pct": round(value / account_size * 100, 2) if account_size else 0.0,
        } for ticker, value in position_values.items()),
        key=lambda row: row["value"], reverse=True,
    )[:5]
    portfolio_risk_summary = {
        "sector_exposure_pct": sector_exposure,
        "concentration_flags": concentration_flags,
        "position_count": len(tickers),
        "account_size": account_size,
        "gross_position_value": round(gross_value, 2),
        "gross_exposure_pct": round(gross_value / account_size * 100, 2) if account_size else 0.0,
        "unallocated_value": round(max(0.0, account_size - gross_value), 2) if account_size else None,
        "largest_positions": largest_positions,
    }

    return public_contract.user_workspace_payload({
        "holdings": holdings,
        "position_notes": state.get("position_notes") or {},
        "settings": settings,
        "account_size": account_size,
        "risk_per_trade": risk_per_trade,
        "max_position_pct": max_position_pct,
        "position_decisions": position_decisions,
        "portfolio_risk_summary": portfolio_risk_summary,
    })


def ideas(user_id: str) -> dict[str, Any]:
    state = _workspace_state(user_id)
    runs = state.get("idea_discovery_runs") if isinstance(state.get("idea_discovery_runs"), list) else []
    normalized = []
    for run in runs[:8]:
        if not isinstance(run, dict):
            continue
        run = dict(run)
        run["run_id"] = _idea_run_id(run)
        normalized.append(run)
    return public_contract.ideas_payload(normalized)


def _idea_run_id(run: dict[str, Any]) -> str:
    existing = str(run.get("run_id") or "").strip()
    if existing:
        return existing
    seed = f"{run.get('ts') or run.get('created_at') or ''}|{run.get('query') or ''}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:20]


def _saved_idea_run(user_id: str, run_id: str) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    state = _workspace_state(user_id)
    runs = [row for row in (state.get("idea_discovery_runs") or []) if isinstance(row, dict)]
    target = next((row for row in runs if _idea_run_id(row) == str(run_id)), None)
    if target is None:
        raise NotFoundError("Saved idea screen was not found.")
    return state, runs, target


def request_ideas(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    query = str((payload or {}).get("query") or "").strip()
    if len(query) < 8:
        raise ValueError("Write a little more about the theme you want.")
    universe = str((payload or {}).get("universe") or "").strip()
    job_id = backend_layer.enqueue_job(
        "idea_discovery", payload={"query": query, "universe": universe, "user_id": user_id},
        priority=30, requested_by=f"api:{user_id}", dedupe_active=False,
    )
    return {"status": "queued", "request_id": job_id, "poll_url": f"/v1/idea-requests/{job_id}"}


def rerun_ideas(user_id: str, run_id: str) -> dict[str, Any]:
    _state, _runs, target = _saved_idea_run(user_id, run_id)
    return request_ideas(user_id, {
        "query": target.get("query"),
        "universe": target.get("universe") or "",
    })


def refresh_idea_metrics(user_id: str, run_id: str) -> dict[str, Any]:
    _state, _runs, target = _saved_idea_run(user_id, run_id)
    job_id = backend_layer.enqueue_job(
        "idea_discovery",
        payload={
            "mode": "metrics_refresh",
            "run_id": _idea_run_id(target),
            "user_id": user_id,
        },
        priority=25,
        requested_by=f"api:{user_id}",
        dedupe_active=False,
    )
    return {"status": "queued", "request_id": job_id, "poll_url": f"/v1/idea-requests/{job_id}"}


def delete_idea_run(user_id: str, run_id: str) -> dict[str, Any]:
    state, runs, _target = _saved_idea_run(user_id, run_id)
    updated = [row for row in runs if _idea_run_id(row) != str(run_id)]
    clean_state = {key: value for key, value in state.items() if key != "_revision"}
    clean_state["idea_discovery_runs"] = updated
    with backend_layer.db_connection() as conn:
        with conn.cursor() as cur:
            user_state_store.save(cur, user_id, clean_state)
    return ideas(user_id)


def idea_request(job_id: str, user_id: str) -> dict[str, Any]:
    job = backend_layer.get_job(job_id)
    if not job or job.get("requested_by") != f"api:{user_id}" or job.get("job_type") != "idea_discovery":
        raise NotFoundError("Idea request was not found.")
    status = str(job.get("status") or "queued").lower()
    result = {"status": status, "request_id": str(job["id"]), "poll_url": f"/v1/idea-requests/{job_id}"}
    if status == "succeeded":
        result.update({"status": "ready", "ideas": ideas(user_id)})
    elif status in {"failed", "cancelled"}:
        result["message"] = "The idea screen could not be completed. Please try again."
    return result


def methodology() -> dict[str, Any]:
    return public_contract.methodology_payload()


def _age_minutes(value: Any) -> float | None:
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return round(max(0.0, (datetime.now(timezone.utc) - stamp).total_seconds() / 60.0), 1)
    except (TypeError, ValueError):
        return None


def system_health(user_id: str) -> dict[str, Any]:
    """Fast persisted-state audit; never calls Yahoo or Claude."""
    state = _workspace_state(user_id)
    tickers = [normalize_ticker(item) for item in state.get("watchlist", []) if str(item or "").strip()]
    rules = backend_layer.read_json_table_many("rule_outputs", tickers)
    markets = backend_layer.read_json_table_many("market_snapshots", tickers)
    reports = backend_layer.read_json_table_many("research_reports", tickers)
    memos = backend_layer.read_json_table_many("pm_memos", tickers)
    issues = []
    coverage = {"market": 0, "decision": 0, "pm_memo": 0, "full_report": 0}
    for ticker in tickers:
        market, rule, memo, report = markets.get(ticker) or {}, rules.get(ticker) or {}, memos.get(ticker) or {}, reports.get(ticker) or {}
        if market:
            coverage["market"] += 1
        else:
            issues.append({"ticker": ticker, "kind": "market_missing", "severity": "high"})
        if rule.get("decision_receipt"):
            coverage["decision"] += 1
        else:
            issues.append({"ticker": ticker, "kind": "decision_missing", "severity": "high"})
        if memo:
            coverage["pm_memo"] += 1
        research = public_contract.research_payload(ticker, report=report, memo=memo, market=market, rule=rule)
        if research.get("full_report_available"):
            coverage["full_report"] += 1
        age = _age_minutes(market.get("updated_at") or market.get("ts") or market.get("market_updated_at"))
        if age is not None and age > 1440:
            issues.append({"ticker": ticker, "kind": "market_stale", "severity": "medium", "age_minutes": age})
        issue = research_reliability.research_issue(research)
        if issue:
            issues.append({"ticker": ticker, **issue})
    jobs = []
    try:
        jobs = backend_layer.latest_jobs(limit=25)
    except (RuntimeError, TypeError):
        jobs = []
        issues.append({"kind": "worker_history_unavailable", "severity": "medium"})
    trial = research_reliability.experiment_health()
    retries = backend_layer.research_retry_states(tickers)
    retry_health = research_reliability.retry_window((retries or {}).get("__provider__", {}))
    if retry_health.get("cooling_down"):
        issues.append({"kind": "research_provider_paused", "severity": "medium",
                       "error_code": retry_health.get("error_code"), "retry_after": retry_health.get("retry_after")})
    if trial["status"] != "eligible":
        issues.append({"kind": "prospective_trial_blocked", "severity": "medium", "reason": trial.get("reason")})
    job_counts: dict[str, int] = {}
    for job in jobs:
        status = str(job.get("status") or "unknown").lower()
        job_counts[status] = job_counts.get(status, 0) + 1
    return {
        "contract_version": public_contract.PUBLIC_CONTRACT_VERSION,
        "meta": public_contract.response_meta(engine_version="saved-canonical-output", freshness="live"),
        "status": "ok" if backend_layer.has_database() and not any(i["severity"] in {"high", "medium"} for i in issues) else "needs_attention",
        "storage": {"ok": backend_layer.has_database()},
        "watchlist_count": len(tickers),
        "coverage": coverage,
        "issues": issues,
        "issue_count": len(issues),
        "worker_jobs": {"counts": job_counts, "recent": [
            {**{key: job.get(key) for key in ("id", "job_type", "status", "created_at", "started_at", "completed_at", "updated_at")},
             "ticker": job.get("ticker") if job.get("ticker") in tickers else None}
            for job in jobs
        ]},
        "prospective_trial": trial,
        "research_provider": retry_health,
        "checks": {"external_market_calls": False, "external_ai_calls": False},
    }


def _shadow_rule_summary(tickers: list[str], rules: dict[str, Any]) -> list[dict[str, Any]]:
    """Aggregate live-state shadow_evaluations already computed by the worker.

    Each ticker's rule_outputs row carries a shadow_evaluations list (see
    engine_candidates.shadow_evaluations) — candidate rule variants evaluated
    beside the live engine but never wired into the production action. This
    turns that per-ticker data, already computed and stored, into a
    watchlist-wide view of how often each candidate would have called it
    differently from what's actually live, so a candidate's real-world
    divergence is visible before anyone considers promoting it.
    """
    candidates: dict[str, dict[str, Any]] = {}
    for ticker in tickers:
        rule = rules.get(ticker) or {}
        evaluations = rule.get("shadow_evaluations")
        if not isinstance(evaluations, list):
            continue
        for entry in evaluations:
            if not isinstance(entry, dict):
                continue
            key = entry.get("candidate")
            if not key:
                continue
            bucket = candidates.setdefault(key, {
                "candidate": key,
                "version": entry.get("version"),
                "evaluated_count": 0,
                "differs_count": 0,
                "examples": [],
            })
            bucket["evaluated_count"] += 1
            if entry.get("differs_from_live"):
                bucket["differs_count"] += 1
                if len(bucket["examples"]) < 5:
                    bucket["examples"].append({
                        "ticker": ticker,
                        "candidate_action": entry.get("action"),
                        "reason": entry.get("reason"),
                    })
    rows = []
    for bucket in candidates.values():
        evaluated = bucket["evaluated_count"]
        rows.append({
            "candidate": bucket["candidate"],
            "version": bucket["version"],
            "evaluated_count": evaluated,
            "differs_count": bucket["differs_count"],
            "differs_pct": round(bucket["differs_count"] / evaluated * 100, 1) if evaluated else None,
            "examples": bucket["examples"],
        })
    rows.sort(key=lambda row: row["candidate"])
    return rows


def calibration(user_id: str, *, include_cases: bool = False, case_offset: int = 0, case_limit: int = 50) -> dict[str, Any]:
    # Legacy owner state can include a copy of the entire decision history.
    # This page needs only ticker names, not that multi-megabyte private blob.
    with backend_layer.db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT value->'watchlist' FROM user_app_state WHERE user_id = %s::uuid", (user_state_store.normalize_user_id(user_id),))
            row = cur.fetchone()
    watchlist = row[0] if row and isinstance(row[0], list) else []
    tickers = [normalize_ticker(item) for item in watchlist if str(item or "").strip()]
    rules = backend_layer.read_json_table_many("rule_outputs", tickers) if tickers else {}
    evidence = backend_layer.read_rule_evidence(include_cases=include_cases, case_offset=case_offset, case_limit=case_limit)
    evidence["performance_context"] = research_reliability.performance_context(evidence)
    return {
        "meta": public_contract.response_meta(),
        "calibration": evidence,
        "shadow_rules": _shadow_rule_summary(tickers, rules),
    }


def engine_updates() -> dict[str, Any]:
    """Owner-only governance feed; authorization is enforced by api_service."""
    return engine_updates_payload()


def performance() -> dict[str, Any]:
    """Small owner-only report; never downloads the decision-history case blob."""
    import backtest_store
    with backend_layer.db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT payload FROM engine_review_status WHERE key='claude_comparison_summary'")
            row = cur.fetchone()
    comparison = row[0] if row and isinstance(row[0], dict) else {
        "status": "collecting", "version": "independent-claude-2026.10-v1", "groups": [],
        "basis": "nonoverlapping_paired_checkpoint_means_not_portfolio_returns", "calendar_sale": False}
    with backend_layer.db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT key,payload FROM engine_review_status WHERE key IN ('performance_coverage','forward_paper_performance','validation_performance')")
            supplemental = {key: value for key, value in cur.fetchall()}
    return {"meta": public_contract.response_meta(),
            "market_validation": supplemental.get("validation_performance", {"status":"not_registered","actual_account_performance":False}),
            "decision_history_coverage": supplemental.get("performance_coverage", {"status":"unavailable"}),
            "forward_paper_performance": supplemental.get("forward_paper_performance", {"status":"not_started","actual_account_performance":False}),
            "broad_universe_replay": backtest_store.read(backend_layer, series="broad_universe"),
            "historical_replay": backtest_store.read(backend_layer),
            "prior_year_replay": backtest_store.read(backend_layer, series="prior_years"),
            "claude_comparison": comparison,
            "prospective_trial": research_reliability.experiment_health(),
            "forward_portfolio_performance": {"status": "not_established",
                "reason": "Signal checkpoints are not a cash-and-position portfolio ledger."}}


def record_validation_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """Owner authorization is enforced by api_service; server arrival is authoritative."""
    from datetime import datetime, timezone
    from pathlib import Path
    from validation_store import Store
    from validation_ingest import record_plan
    from validation_capture import market_window
    from validation_protocol import verify
    now=datetime.now(timezone.utc).isoformat()
    with backend_layer.db_connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                store=Store(cur);store.initialize();store.lock()
                key=store.active()
                if not key:raise ValueError('No registered validation protocol')
                spec=store.get(key,'protocol','registered');verify(spec,Path(__file__).parent)
                return record_plan(store,spec,plan,now,market_window(plan['session']))


def performance_tracker() -> dict[str, Any]:
    import performance_tracker as tracker
    return {'meta':public_contract.response_meta(),**tracker.read(backend_layer)}


def performance_tracker_csv() -> str:
    import performance_tracker as tracker
    return tracker.csv_export(tracker.read(backend_layer))
