"""Durable backend primitives for Trading Desk.

This module is intentionally independent from Streamlit. The current app can
import it to enqueue work, and a future FastAPI service or React frontend can
use the same tables without inheriting Streamlit's rerun model.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import uuid
import threading
import copy
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterable

try:
    from psycopg_pool import ConnectionPool
except Exception:  # pragma: no cover - lets local imports survive without deps
    ConnectionPool = None


JOB_TYPES = {
    "market_snapshot",
    "watchlist_market_scan",
    "full_report",
    "market_regime_daily",
    "repair_missing_data",
    "idea_discovery",
}

TERMINAL_JOB_STATUSES = {"succeeded", "failed", "cancelled"}

_POOL = None


def database_url() -> str:
    """Read DATABASE_URL from env, then Streamlit secrets when available."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        return _clean_database_url(url)
    try:
        import streamlit as st  # type: ignore

        return _clean_database_url(str(st.secrets.get("DATABASE_URL", "")).strip())
    except Exception:
        return ""


def _clean_database_url(url: str) -> str:
    url = str(url or "").strip().strip('"').strip("'")
    # Clean URLs copied from docs/chat with markdown artifacts, e.g.
    # postgresql://...@[host:5432/postgres](http://host:5432/postgres)
    url = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", url)
    url = re.sub(r"(?<=:)\[([^\]@]*)\](?=@)", r"\1", url)
    url = re.sub(r"(?<=@)\[([^\]]+)\]", r"\1", url)
    if url.startswith(("postgres://", "postgresql://")) and "sslmode=" not in url:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}sslmode=require"
    return url


def has_database() -> bool:
    return bool(database_url())


def get_pool():
    global _POOL
    if _POOL is None:
        if ConnectionPool is None:
            raise RuntimeError("psycopg-pool is not installed.")
        url = database_url()
        if not url:
            raise RuntimeError("DATABASE_URL is not configured.")
        _POOL = ConnectionPool(
            url,
            min_size=1,
            timeout=5,
            max_size=5,
            max_idle=60,
            max_lifetime=300,
            reconnect_timeout=10,
            kwargs={"autocommit": True},
            check=ConnectionPool.check_connection,
        )
    return _POOL


def reset_pool() -> None:
    global _POOL
    pool = _POOL
    _POOL = None
    if pool is not None:
        try:
            pool.close()
        except Exception:
            pass


def _is_transient_db_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(
        token in message
        for token in (
            "ssl connection has been closed",
            "consuming input failed",
            "server closed the connection",
            "connection is closed",
            "terminating connection",
            "connection timeout",
            "could not receive data",
        )
    )


class DatabaseUnavailable(RuntimeError):
    """Temporary upstream outage; clients should respect the cooldown."""


_db_unavailable_until = 0.0


@contextmanager
def db_connection():
    global _db_unavailable_until
    if time.monotonic() < _db_unavailable_until:
        raise DatabaseUnavailable("Database retry cooldown is active.")
    last_error = None
    for attempt in range(2):
        try:
            with get_pool().connection() as conn:
                yield conn
            return
        except Exception as exc:
            last_error = exc
            if attempt == 0 and _is_transient_db_error(exc):
                reset_pool()
                continue
            if type(exc).__name__ in {"OperationalError", "PoolTimeout"} or any(
                marker in str(exc).lower() for marker in ("exceed_egress_quota", "quota exceeded", "service restricted")
            ):
                _db_unavailable_until = time.monotonic() + 60
                raise DatabaseUnavailable("Database is temporarily unavailable.") from exc
            raise
    if last_error:
        raise last_error


def json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, set):
        return [json_safe(v) for v in sorted(value, key=str)]
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            return str(value)
    if hasattr(value, "item"):
        try:
            return json_safe(value.item())
        except Exception:
            return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def json_dumps(value: Any) -> str:
    return json.dumps(json_safe(value), allow_nan=False, sort_keys=True, separators=(",", ":"))


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


_schema_ready_url = None
_schema_lock = threading.Lock()


def ensure_backend_schema() -> None:
    """Bootstrap once per database/process; failures remain retryable."""
    global _schema_ready_url
    url = database_url()
    with _schema_lock:
        if _schema_ready_url == url:
            return
        _create_backend_schema()
        _schema_ready_url = url


def _create_backend_schema() -> None:
    """Create backend tables. Safe to call on every app boot."""
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS user_app_state (
                    user_id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
                    value JSONB NOT NULL DEFAULT '{}'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute("ALTER TABLE user_app_state ENABLE ROW LEVEL SECURITY")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS watchlist_assets (
                    ticker TEXT PRIMARY KEY,
                    asset_type TEXT DEFAULT 'stock',
                    name TEXT,
                    sector TEXT,
                    industry TEXT,
                    exchange TEXT,
                    enabled BOOLEAN NOT NULL DEFAULT TRUE,
                    notes TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS market_snapshots (
                    ticker TEXT PRIMARY KEY,
                    payload JSONB NOT NULL,
                    source TEXT NOT NULL DEFAULT 'yahoo',
                    as_of TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS rule_outputs (
                    ticker TEXT PRIMARY KEY,
                    action TEXT,
                    trigger_text TEXT,
                    invalidation_text TEXT,
                    setup_type TEXT,
                    confidence NUMERIC,
                    payload JSONB NOT NULL,
                    market_updated_at TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS pm_memos (
                    ticker TEXT PRIMARY KEY,
                    payload JSONB NOT NULL,
                    source TEXT,
                    generated_at TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS research_reports (
                    ticker TEXT PRIMARY KEY,
                    payload JSONB NOT NULL,
                    source TEXT,
                    generated_at TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS holdings (
                    ticker TEXT PRIMARY KEY,
                    payload JSONB NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS decisions_log (
                    id TEXT PRIMARY KEY,
                    entry JSONB NOT NULL,
                    entry_ts TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS engine_review_status (
                    key TEXT PRIMARY KEY,
                    payload JSONB NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS market_regime_daily (
                    day DATE PRIMARY KEY,
                    payload JSONB NOT NULL,
                    source TEXT,
                    generated_at TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS refresh_jobs (
                    id UUID PRIMARY KEY,
                    job_type TEXT NOT NULL,
                    ticker TEXT,
                    status TEXT NOT NULL DEFAULT 'queued',
                    priority INTEGER NOT NULL DEFAULT 100,
                    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
                    result JSONB,
                    error TEXT,
                    requested_by TEXT,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    started_at TIMESTAMPTZ,
                    completed_at TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS refresh_jobs_status_priority_idx
                ON refresh_jobs (status, priority, created_at)
                """
            )
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS refresh_jobs_ticker_idx
                ON refresh_jobs (ticker, created_at DESC)
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS notification_outbox (
                    id UUID PRIMARY KEY,
                    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                    digest_key TEXT NOT NULL UNIQUE,
                    recipient TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    html TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    provider_id TEXT,
                    error TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    started_at TIMESTAMPTZ,
                    completed_at TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute("ALTER TABLE notification_outbox ENABLE ROW LEVEL SECURITY")
            cur.execute("ALTER TABLE notification_outbox ADD COLUMN IF NOT EXISTS text_body TEXT")
            cur.execute("ALTER TABLE notification_outbox ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ")
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS notification_outbox_status_idx
                ON notification_outbox (status, created_at)
                """
            )


def sync_watchlist_assets(tickers: Iterable[str]) -> None:
    clean = [str(t or "").upper().strip() for t in tickers]
    clean = [t for t in dict.fromkeys(clean) if t]
    if not clean:
        return
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            for ticker in clean:
                cur.execute(
                    """
                    INSERT INTO watchlist_assets (ticker, enabled, updated_at)
                    VALUES (%s, TRUE, NOW())
                    ON CONFLICT (ticker) DO UPDATE
                        SET enabled = TRUE, updated_at = NOW()
                    """,
                    (ticker,),
                )


def enqueue_notification(
    *,
    user_id: str,
    digest_key: str,
    recipient: str,
    subject: str,
    html: str,
    text_body: str | None = None,
    expires_at: str | None = None,
) -> str | None:
    """Queue one idempotent email. Existing digest keys are never duplicated."""
    row_id = str(uuid.uuid4())
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO notification_outbox
                    (id, user_id, digest_key, recipient, subject, html, text_body, expires_at, status, updated_at)
                VALUES (%s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s::timestamptz, 'queued', NOW())
                ON CONFLICT (digest_key) DO NOTHING
                RETURNING id::text
                """,
                (row_id, str(user_id), str(digest_key), str(recipient), str(subject), str(html), text_body, expires_at),
            )
            row = cur.fetchone()
            return str(row[0]) if row else None


def claim_notifications(*, limit: int = 10, max_attempts: int = 3) -> list[dict[str, Any]]:
    """Atomically claim queued delivery rows without returning data to logs."""
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH claimed AS (
                    SELECT id
                    FROM notification_outbox n0
                    WHERE EXISTS (SELECT 1 FROM user_app_state u WHERE u.user_id = n0.user_id
                        AND LOWER(u.value->'notification_preferences'->>'email') = LOWER(n0.recipient)
                        AND LOWER(u.value->'notification_preferences'->>'delivery_enabled') IN ('true', 't', 'yes', 'y', 'on', '1'))
                      AND (status IN ('queued', 'retry') OR (status = 'sending' AND started_at < NOW() - INTERVAL '5 minutes'))
                      AND (expires_at IS NULL OR expires_at > NOW())
                      AND created_at > NOW() - INTERVAL '23 hours'
                      AND attempts < %s
                    ORDER BY created_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT %s
                )
                UPDATE notification_outbox n
                SET status = 'sending', attempts = attempts + 1,
                    started_at = NOW(), updated_at = NOW(), error = NULL
                FROM claimed
                WHERE n.id = claimed.id
                RETURNING n.id::text, n.recipient, n.subject, n.html, n.attempts, n.text_body
                """,
                (max(1, int(max_attempts)), max(1, int(limit))),
            )
            return [
                {"id": row[0], "recipient": row[1], "subject": row[2], "html": row[3], "attempts": row[4], "text_body": row[5]}
                for row in cur.fetchall()
            ]


def complete_notification(row_id: str, provider_id: str) -> None:
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE notification_outbox
                SET status = 'sent', provider_id = %s, completed_at = NOW(), updated_at = NOW(), error = NULL
                WHERE id = %s::uuid
                """,
                (str(provider_id), str(row_id)),
            )


def fail_notification(row_id: str, error: str, *, retry: bool = True) -> None:
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE notification_outbox
                SET status = %s, error = %s, updated_at = NOW()
                WHERE id = %s::uuid
                """,
                ("retry" if retry else "failed", str(error or "Delivery failed")[:300], str(row_id)),
            )


def sent_notification_count(digest_keys) -> int:
    """Count outbox rows the provider accepted for these delivery keys."""
    keys = list(dict.fromkeys(digest_keys))
    if not keys:
        return 0
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM notification_outbox WHERE digest_key = ANY(%s) AND status = 'sent'",
                (keys,),
            )
            row = cur.fetchone()
            return int(row[0]) if row else 0


def notification_outbox_health() -> dict[str, int]:
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT status, COUNT(*)
                FROM notification_outbox
                WHERE created_at >= NOW() - INTERVAL '7 days'
                GROUP BY status
                """
            )
            counts = {str(status): int(count) for status, count in cur.fetchall()}
    return {
        "queued": counts.get("queued", 0) + counts.get("retry", 0),
        "sending": counts.get("sending", 0),
        "sent": counts.get("sent", 0),
        "failed": counts.get("failed", 0),
    }


def notification_users(*, channel: str = "daily_digest") -> list[dict[str, Any]]:
    """Return opted-in authenticated users for server-side digest generation."""
    if channel not in {"daily_digest", "market_briefing"}:
        raise ValueError("Unknown notification channel.")
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_id::text, value
                FROM user_app_state
                WHERE LOWER(value->'notification_preferences'->>%s) IN ('true', 't', 'yes', 'y', 'on', '1')
                  AND LOWER(value->'notification_preferences'->>'delivery_enabled') IN ('true', 't', 'yes', 'y', 'on', '1')
                  AND COALESCE(value->'notification_preferences'->>'email', '') <> ''
                """,
                (channel,),
            )
            return [
                {"user_id": str(user_id), "state": value or {}}
                for user_id, value in cur.fetchall()
                if isinstance(value, dict)
            ]


def verified_email_account(email: str) -> str | None:
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id::text FROM auth.users WHERE LOWER(email) = %s AND email_confirmed_at IS NOT NULL", (str(email).strip().lower(),))
            row = cur.fetchone()
            return str(row[0]) if row else None


def enroll_market_briefing(email: str) -> bool:
    """Operator migration only: enroll one existing verified app account by email."""
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO user_app_state (user_id, value, updated_at)
                SELECT id, jsonb_build_object('notification_preferences',
                    jsonb_build_object('market_briefing', TRUE, 'delivery_enabled', TRUE, 'email', LOWER(email))), NOW()
                FROM auth.users WHERE LOWER(email) = %s AND email_confirmed_at IS NOT NULL
                ON CONFLICT (user_id) DO UPDATE
                SET value = jsonb_set(user_app_state.value, '{notification_preferences}',
                    COALESCE(user_app_state.value->'notification_preferences', '{}'::jsonb) ||
                    EXCLUDED.value->'notification_preferences', TRUE), updated_at = NOW()
                RETURNING user_id
            """, (str(email).strip().lower(),))
            return cur.fetchone() is not None


def unsubscribe_notifications(user_id: str, email: str) -> bool:
    """Disable every email channel only when the signed identity and address match."""
    ensure_backend_schema()
    clean_email = str(email or "").strip().lower()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE user_app_state
                SET value = jsonb_set(
                        jsonb_set(
                            jsonb_set(value, '{notification_preferences,daily_digest}', 'false'::jsonb, TRUE),
                            '{notification_preferences,high_priority}', 'false'::jsonb, TRUE
                        ),
                        '{notification_preferences,delivery_enabled}', 'false'::jsonb, TRUE
                    ),
                    updated_at = NOW()
                WHERE user_id = %s::uuid
                  AND LOWER(COALESCE(value->'notification_preferences'->>'email', '')) = %s
                RETURNING user_id
                """,
                (str(user_id), clean_email),
            )
            return cur.fetchone() is not None


def auth_schema_health() -> dict[str, bool]:
    """Read the private-table RLS state without mutating the schema.

    Health checks must remain diagnostic. Running the full schema bootstrap here
    allowed an unrelated DDL failure to turn a correctly migrated auth schema
    into a false ``Needs migration`` result.
    """
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.relname, c.relrowsecurity
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public'
                  AND c.relname IN ('user_app_state', 'notification_outbox')
                """
            )
            rows = {str(name): bool(rls) for name, rls in cur.fetchall()}
    return {
        "user_app_state": rows.get("user_app_state", False),
        "notification_outbox": rows.get("notification_outbox", False),
    }


def stale_watchlist_market_tickers(*, max_age_minutes: int = 10, limit: int = 100) -> list[str]:
    """Enabled watchlist tickers with missing/stale market snapshot rows."""
    if not has_database():
        return []
    ensure_backend_schema()
    age_minutes = max(1, int(max_age_minutes))
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT w.ticker
                FROM watchlist_assets w
                LEFT JOIN market_snapshots m ON m.ticker = w.ticker
                WHERE w.enabled = TRUE
                  AND (
                    m.ticker IS NULL
                    OR m.updated_at < NOW() - (%s::text || ' minutes')::interval
                  )
                ORDER BY COALESCE(m.updated_at, w.created_at) ASC
                LIMIT %s
                """,
                (str(age_minutes), max(1, int(limit))),
            )
            return [str(row[0]).upper().strip() for row in cur.fetchall() if str(row[0] or "").strip()]


def enabled_watchlist_tickers(*, limit: int = 250) -> list[str]:
    """Return the durable union of enabled symbols across user watchlists."""
    if not has_database():
        return []
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ticker
                FROM watchlist_assets
                WHERE enabled = TRUE
                ORDER BY ticker
                LIMIT %s
                """,
                (max(1, int(limit)),),
            )
            return [str(row[0]).upper().strip() for row in cur.fetchall() if str(row[0] or "").strip()]


def recent_auto_rule_decision_exists(ticker: str, signature: str, *, within_days: int = 7) -> bool:
    """True when the same open auto-logged rules call was recently persisted."""
    clean_ticker = str(ticker or "").upper().strip()
    clean_signature = str(signature or "").strip()
    if not clean_ticker or not clean_signature or not has_database():
        return False
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT 1
                FROM decisions_log
                WHERE entry->>'ticker' = %s
                  AND entry->>'rule_signature' = %s
                  AND COALESCE((entry->>'auto_logged')::boolean, FALSE) = TRUE
                  AND (entry->'outcome' IS NULL OR entry->'outcome' = 'null'::jsonb)
                  AND COALESCE(entry_ts, updated_at) >= NOW() - (%s::text || ' days')::interval
                LIMIT 1
                """,
                (clean_ticker, clean_signature, str(max(1, int(within_days)))),
            )
            return cur.fetchone() is not None


def upsert_decision_log(entry: dict[str, Any]) -> None:
    """Persist one decision-log entry without touching the legacy store blob."""
    entry = entry if isinstance(entry, dict) else {}
    entry_id = str(entry.get("id") or "").strip()
    if not entry_id:
        raise ValueError("decision log entry requires id")
    entry_ts = entry.get("ts") or entry.get("created_at") or ""
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO decisions_log (id, entry, entry_ts, updated_at)
                VALUES (%s, %s::jsonb, NULLIF(%s, '')::timestamptz, NOW())
                ON CONFLICT (id) DO UPDATE
                    SET entry = EXCLUDED.entry,
                        entry_ts = EXCLUDED.entry_ts,
                        updated_at = NOW()
                """,
                (entry_id, json_dumps(entry), str(entry_ts or "")),
            )
    _invalidate_decision_logs_cache()


_DECISION_LOGS_CACHE_TTL_SECONDS = 90
_decision_logs_cache: dict[str, Any] = {"at": 0.0, "rows": None}


def _invalidate_decision_logs_cache() -> None:
    with _decision_logs_lock:
        _decision_logs_cache["rows"] = None


class HistoryReadBudgetExceeded(RuntimeError):
    """Full evidence reads reached their rolling data allowance; no truncation."""


def reserve_history_read(cur) -> dict:
    """Reserve estimated payload bytes before any full-history transfer.

    One GB over a rolling 30 days leaves most of the free plan for market,
    research, auth and protocol overhead. This is a history circuit breaker,
    not a claim to meter Supabase's entire organization-level bill.
    """
    limit = 1_000_000_000
    cur.execute("SELECT pg_advisory_xact_lock(726194204)")
    cur.execute("""
        SELECT COALESCE(SUM(octet_length(entry::text)), 0)
        FROM decisions_log
    """)
    payload_bytes = int(cur.fetchone()[0])
    return reserve_history_payload(cur, payload_bytes, acquire_lock=False)


def reserve_history_payload(cur, payload_bytes: int, *, acquire_lock: bool = True) -> dict:
    """Apply the same per-transfer and rolling allowance to bounded evidence reads."""
    payload_bytes = int(payload_bytes)
    if payload_bytes < 0:
        raise ValueError("History payload byte count must be nonnegative")
    limit = 1_000_000_000
    if acquire_lock:
        cur.execute("SELECT pg_advisory_xact_lock(726194204)")
    if payload_bytes > 32_000_000:
        raise HistoryReadBudgetExceeded("Full history exceeds the 32 MB transfer limit; use saved summaries.")
    reserved_bytes = int(payload_bytes * 1.1) + 1024
    cur.execute("""
        SELECT payload FROM engine_review_status WHERE key = 'history_read_budget'
    """)
    row = cur.fetchone()
    ledger = row[0] if row and isinstance(row[0], dict) else {}
    today = datetime.now(timezone.utc).date()
    from datetime import timedelta
    cutoff = (today - timedelta(days=29)).isoformat()
    days = {day: int(amount) for day, amount in (ledger.get('days') or {}).items()
            if cutoff <= day <= today.isoformat()}
    used = sum(days.values())
    if used + reserved_bytes > limit:
        raise HistoryReadBudgetExceeded("Full history data allowance reached; saved summaries remain available.")
    days[today.isoformat()] = days.get(today.isoformat(), 0) + reserved_bytes
    cur.execute("""
        INSERT INTO engine_review_status (key, payload, updated_at)
        VALUES ('history_read_budget', %s::jsonb, NOW())
        ON CONFLICT (key) DO UPDATE SET payload = EXCLUDED.payload, updated_at = NOW()
    """, (json_dumps({'days': days, 'limit_bytes': limit}),))
    return {'reserved_bytes': reserved_bytes, 'rolling_bytes': used + reserved_bytes, 'limit_bytes': limit}


_decision_logs_lock = threading.Lock()


def read_decision_logs(*, limit: int | None = None) -> list[dict[str, Any]]:
    """Reuse unchanged history after a small count/version probe.

    The short hot-cache window remains, but expiry no longer implies downloading
    every entry. Count detects deletion; max(updated_at) detects normal writes.
    """
    with _decision_logs_lock:
        url = database_url()
        cached = _decision_logs_cache.get("rows")
        same_database = _decision_logs_cache.get("database") == url
        if limit is None and cached is not None and same_database and (
                time.monotonic() - _decision_logs_cache["at"]) < _DECISION_LOGS_CACHE_TTL_SECONDS:
            return copy.deepcopy(cached)
        ensure_backend_schema()
        with db_connection() as conn:
            with conn.cursor() as cur:
                version = None
                if limit is None:
                    cur.execute("SELECT COUNT(*), MAX(updated_at) FROM decisions_log")
                    version = cur.fetchone()
                    if cached is not None and same_database and version == _decision_logs_cache.get("version"):
                        _decision_logs_cache["at"] = time.monotonic()
                        return copy.deepcopy(cached)
                query = "SELECT entry FROM decisions_log ORDER BY COALESCE(entry_ts, updated_at) ASC"
                params = ()
                if limit is not None:
                    query += " LIMIT %s"
                    params = (max(1, int(limit)),)
                if limit is None:
                    with conn.transaction():
                        budget = reserve_history_read(cur)
                    print("[history-egress] " + json_dumps(budget))
                cur.execute(query, params)
                rows = [row[0] for row in cur.fetchall() if row and isinstance(row[0], dict)]
        if limit is None:
            _decision_logs_cache.update(rows=copy.deepcopy(rows), at=time.monotonic(), version=version, database=url)
        return rows


def import_rule_decision_logs(entries: Iterable[dict[str, Any]]) -> int:
    """Append missing frozen engine calls; never replace worker-scored records.

    The caller must verify owner access before importing account history. Private
    notes, positions, user/Claude choices and manually scored rows are excluded.
    """
    allowed = {
        "id", "ts", "ticker", "price", "rule_action", "rule_state", "rule_signature",
        "rule_source", "rule_autolog_version", "rule_engine_version", "rule_trace",
        "setup_score", "reward_risk", "rs", "vol_ratio", "decision_context",
        "trigger_kind", "trigger_summary", "trigger_status", "entry_is_projected",
        "auto_logged", "source", "source_label", "decision_receipt", "decision_attribution",
        "decision_inputs", "decision_invariant_issues", "shadow_evaluations",
        "entry_price", "stop_price", "target1_price", "target2_price",
        "trigger_price", "invalidation_price",
        "rule_implementation", "rule_code_fingerprint", "deployment_revision",
    }
    rows = []
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("id") or not entry.get("ts"):
            continue
        if not (entry.get("auto_logged") or entry.get("source") == "rules_engine"):
            continue
        row = {key: value for key, value in entry.items() if key in allowed}
        outcome = entry.get("outcome")
        row["outcome"] = outcome if isinstance(outcome, dict) and outcome.get("auto_scored") else None
        rows.append(row)
    if not rows:
        return 0
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO decisions_log (id, entry, entry_ts, updated_at)
                SELECT item->>'id', item, NULLIF(item->>'ts', '')::timestamptz, NOW()
                FROM jsonb_array_elements(%s::jsonb) AS item
                ON CONFLICT (id) DO NOTHING
                """,
                (json_dumps(rows),),
            )
            inserted = max(0, cur.rowcount)
    if inserted:
        _invalidate_decision_logs_cache()
    return inserted


def read_rule_evidence(*, include_cases: bool = False, case_offset: int = 0, case_limit: int = 50) -> dict[str, Any]:
    """Serve published evidence; a web request must never scan decision history."""
    report = dict(read_engine_review_status())
    report.update({"evidence_scope": "engine", "source": "worker_published_decisions_log"})
    report["publication_status"] = "ready" if report.get("evidence_id") else "pending"
    report["case_review_available"] = bool(include_cases and report.get("case_publication_id"))
    if not include_cases:
        for field in ("performance_slices", "failure_patterns", "weakest_cases", "review_cases", "case_publication_id", "case_count"):
            report.pop(field, None)
    if include_cases:
        offset = max(0, int(case_offset))
        limit = max(1, min(50, int(case_limit)))
        publication_id = report.get("case_publication_id")
        cases = []
        if publication_id:
            # SQL slices the saved, already-evaluated cases before transfer.
            with db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        SELECT item
                        FROM engine_review_status,
                             jsonb_array_elements(payload->'review_cases') WITH ORDINALITY AS c(item, n)
                        WHERE key = %s AND n > %s AND n <= %s
                        ORDER BY n
                    """, ("cases:" + str(publication_id), offset, offset + limit))
                    cases = [row[0] for row in cur.fetchall()]
        total = int(report.get("case_count") or 0)
        report["review_cases"] = cases
        report["case_pagination"] = {
            "offset": offset, "limit": limit, "total": total,
            "next_offset": offset + len(cases) if cases and offset + len(cases) < total else None,
            "evidence_id": report.get("evidence_id"),
        }
        import backtest_store
        report["historical_replay"] = backtest_store.read(__import__(__name__))
    return report


def write_engine_review_status(payload: dict[str, Any]) -> None:
    """Persist the latest calibration alert snapshot for cheap UI reads."""
    payload = dict(payload or {})
    cases = payload.pop("review_cases", None)
    if isinstance(cases, list):
        publication_id = str(uuid.uuid4())
        payload.update({"case_publication_id": publication_id, "case_count": len(cases)})
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            if isinstance(cases, list):
                # Publish cases first; only then expose their pointer. A failed
                # publication leaves the previous summary intact.
                cur.execute("""
                    INSERT INTO engine_review_status (key, payload, updated_at)
                    VALUES (%s, %s::jsonb, NOW())
                """, ("cases:" + publication_id, json_dumps({"review_cases": cases})))
            cur.execute(
                """
                INSERT INTO engine_review_status (key, payload, updated_at)
                VALUES ('current', %s::jsonb, NOW())
                ON CONFLICT (key) DO UPDATE
                    SET payload = EXCLUDED.payload,
                        updated_at = NOW()
                """,
                (json_dumps(payload or {}),),
            )


def read_engine_review_status() -> dict[str, Any]:
    """Read the worker-generated calibration alert snapshot."""
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT payload FROM engine_review_status WHERE key = 'current'")
            row = cur.fetchone()
    return row[0] if row and isinstance(row[0], dict) else {}


def reserve_outcome_scoring_attempt() -> bool:
    """Atomically limit failed/restarted full-history scans to once per six hours.

    The successful publication still enforces the existing twenty-hour gate.
    This reservation survives process restarts and competing workers; failures
    cannot turn a missing/malformed publication into five-minute full scans.
    """
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO engine_review_status (key, payload, updated_at)
                VALUES ('outcome_scoring_attempt', '{}'::jsonb, NOW())
                ON CONFLICT (key) DO UPDATE SET updated_at = NOW()
                WHERE engine_review_status.updated_at < NOW() - INTERVAL '6 hours'
                RETURNING key
            """)
            return cur.fetchone() is not None


def reserve_outcome_scoring_recovery() -> bool:
    """One operator recovery for the bounded-reader migration; never reset retries.

    The fixed key cannot be reused. The normal six-hour attempt row, twenty-hour
    publication check, history allowance and all AI day claims remain unchanged.
    """
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO engine_review_status (key, payload, updated_at)
                VALUES ('bounded_outcome_recovery_v1', '{"purpose":"bounded_reader_migration"}'::jsonb, NOW())
                ON CONFLICT (key) DO NOTHING RETURNING key
            """)
            return cur.fetchone() is not None


def enqueue_job(
    job_type: str,
    *,
    ticker: str | None = None,
    payload: dict[str, Any] | None = None,
    priority: int = 100,
    requested_by: str = "streamlit",
    dedupe_active: bool = True,
) -> str | None:
    """Create a durable refresh job and return its id.

    If an equivalent queued/running job already exists, returns that job id.
    """
    job_type = str(job_type or "").strip()
    if job_type not in JOB_TYPES:
        raise ValueError(f"Unknown job_type: {job_type}")
    clean_ticker = str(ticker or "").upper().strip() or None
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            if dedupe_active:
                cur.execute(
                    """
                    SELECT id
                    FROM refresh_jobs
                    WHERE job_type = %s
                      AND COALESCE(ticker, '') = COALESCE(%s, '')
                      AND status IN ('queued', 'running')
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (job_type, clean_ticker),
                )
                row = cur.fetchone()
                if row:
                    return str(row[0])
            job_id = str(uuid.uuid4())
            cur.execute(
                """
                INSERT INTO refresh_jobs
                    (id, job_type, ticker, status, priority, payload, requested_by)
                VALUES
                    (%s, %s, %s, 'queued', %s, %s::jsonb, %s)
                """,
                (job_id, job_type, clean_ticker, int(priority), json_dumps(payload or {}), requested_by),
            )
            return job_id


def research_retry_states(tickers: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Small per-ticker aggregates, not downloaded research or job payloads."""
    clean = list(dict.fromkeys(str(t).upper().strip() for t in tickers if str(t).strip()))[:250]
    if not clean or not has_database():
        return {}
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                WITH jobs AS (
                    SELECT ticker, status, updated_at,
                           result->'research_diagnostics'->>'error_code' AS code,
                           MAX(updated_at) FILTER (WHERE status = 'succeeded') OVER (PARTITION BY ticker) AS last_good
                    FROM refresh_jobs
                    WHERE job_type = 'full_report' AND ticker = ANY(%s)
                      AND updated_at >= NOW() - INTERVAL '7 days'
                )
                SELECT ticker, COUNT(*), MAX(updated_at),
                       (ARRAY_AGG(code ORDER BY updated_at DESC))[1]
                FROM jobs WHERE status = 'failed' AND (last_good IS NULL OR updated_at > last_good)
                GROUP BY ticker
            """, (clean,))
            states = {str(t): {"failures": int(n), "last_failed_at": stamp.isoformat(), "error_code": code}
                      for t, n, stamp, code in cur.fetchall()}
            cur.execute("""
                SELECT j.updated_at, j.result->'research_diagnostics'->>'error_code'
                FROM refresh_jobs j
                WHERE j.job_type = 'full_report' AND j.status = 'failed'
                  AND j.result->'research_diagnostics'->>'error_code' IN ('provider_auth', 'provider_quota')
                  AND j.updated_at >= NOW() - INTERVAL '24 hours'
                  AND NOT EXISTS (SELECT 1 FROM refresh_jobs good
                      WHERE good.job_type = 'full_report' AND good.status = 'succeeded'
                        AND good.updated_at > j.updated_at)
                ORDER BY j.updated_at DESC LIMIT 1
            """)
            last_provider_failure = cur.fetchone()
            if last_provider_failure:
                states["__provider__"] = {"failures": 1, "last_failed_at": last_provider_failure[0].isoformat(),
                                          "error_code": last_provider_failure[1]}
            return states


def latest_jobs(ticker: str | None = None, limit: int = 8, *, summary: bool = False) -> list[dict[str, Any]]:
    if not has_database():
        return []
    ensure_backend_schema()
    clean_ticker = str(ticker or "").upper().strip()
    result_column = "jsonb_build_object('errors', result->'errors')" if summary else "result"
    with db_connection() as conn:
        with conn.cursor() as cur:
            if clean_ticker:
                cur.execute(
                    f"""
                    SELECT id, job_type, ticker, status, {result_column}, error, created_at,
                           started_at, completed_at, updated_at
                    FROM refresh_jobs
                    WHERE ticker = %s OR ticker IS NULL
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (clean_ticker, int(limit)),
                )
            else:
                cur.execute(
                    f"""
                    SELECT id, job_type, ticker, status, {result_column}, error, created_at,
                           started_at, completed_at, updated_at
                    FROM refresh_jobs
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (int(limit),),
                )
            rows = cur.fetchall()
    jobs = []
    for row in rows:
        jobs.append(
            {
                "id": str(row[0]),
                "job_type": row[1],
                "ticker": row[2],
                "status": row[3],
                "result": row[4] or {},
                "error": row[5],
                "created_at": row[6],
                "started_at": row[7],
                "completed_at": row[8],
                "updated_at": row[9],
            }
        )
    return jobs


def get_job(job_id: str) -> dict[str, Any] | None:
    """Return one refresh job without exposing unrelated queue records."""
    if not has_database():
        return None
    try:
        clean_id = str(uuid.UUID(str(job_id or "").strip()))
    except (TypeError, ValueError, AttributeError):
        return None
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, job_type, ticker, status, result, error, requested_by,
                       created_at, started_at, completed_at, updated_at
                FROM refresh_jobs
                WHERE id = %s
                LIMIT 1
                """,
                (clean_id,),
            )
            row = cur.fetchone()
    if not row:
        return None
    return {
        "id": str(row[0]),
        "job_type": row[1],
        "ticker": row[2],
        "status": row[3],
        "result": row[4] or {},
        "error": row[5],
        "requested_by": row[6],
        "created_at": row[7],
        "started_at": row[8],
        "completed_at": row[9],
        "updated_at": row[10],
    }


def retry_failed_jobs(
    ticker: str | None = None,
    job_type: str | None = None,
    *,
    error_contains: str | None = None,
    limit: int = 50,
) -> int:
    """Move recent failed jobs back to queued so the worker can retry them."""
    if not has_database():
        return 0
    clean_ticker = str(ticker or "").upper().strip()
    clean_job_type = str(job_type or "").strip()
    if clean_job_type and clean_job_type not in JOB_TYPES:
        raise ValueError(f"Unknown job_type: {clean_job_type}")
    ensure_backend_schema()
    clauses = ["status = 'failed'"]
    params: list[Any] = []
    if clean_ticker:
        clauses.append("ticker = %s")
        params.append(clean_ticker)
    if clean_job_type:
        clauses.append("job_type = %s")
        params.append(clean_job_type)
    clean_error = str(error_contains or "").strip()
    if clean_error:
        clauses.append("error ILIKE %s")
        params.append(f"%{clean_error}%")
    params.append(max(1, int(limit)))
    where_sql = " AND ".join(clauses)
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                WITH retry AS (
                    SELECT id
                    FROM refresh_jobs
                    WHERE {where_sql}
                    ORDER BY updated_at DESC
                    LIMIT %s
                )
                UPDATE refresh_jobs j
                SET status = 'queued',
                    error = NULL,
                    result = '{{}}'::jsonb,
                    started_at = NULL,
                    completed_at = NULL,
                    updated_at = NOW()
                FROM retry
                WHERE j.id = retry.id
                """,
                tuple(params),
            )
            return int(cur.rowcount or 0)


def retire_job_type(job_type: str, *, statuses: Iterable[str] = ("queued", "failed"), limit: int = 500) -> int:
    """Delete obsolete queued/failed jobs for a job type the worker no longer supports."""
    if not has_database():
        return 0
    clean_job_type = str(job_type or "").strip()
    if not clean_job_type:
        return 0
    clean_statuses = [str(status or "").strip() for status in statuses]
    clean_statuses = [status for status in dict.fromkeys(clean_statuses) if status]
    if not clean_statuses:
        return 0
    ensure_backend_schema()
    placeholders = ", ".join(["%s"] * len(clean_statuses))
    params: list[Any] = [clean_job_type, *clean_statuses, max(1, int(limit))]
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                WITH retired AS (
                    SELECT id
                    FROM refresh_jobs
                    WHERE job_type = %s
                      AND status IN ({placeholders})
                    ORDER BY updated_at DESC
                    LIMIT %s
                )
                DELETE FROM refresh_jobs j
                USING retired
                WHERE j.id = retired.id
                """,
                tuple(params),
            )
            return int(cur.rowcount or 0)


def recover_stale_running_jobs(*, max_age_minutes: int = 30, limit: int = 50) -> int:
    """Requeue running jobs whose worker disappeared before marking completion."""
    if not has_database():
        return 0
    ensure_backend_schema()
    age_minutes = max(5, int(max_age_minutes))
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH stale AS (
                    SELECT id
                    FROM refresh_jobs
                    WHERE status = 'running'
                      AND COALESCE(started_at, updated_at, created_at) < NOW() - (%s::text || ' minutes')::interval
                    ORDER BY COALESCE(started_at, updated_at, created_at) ASC
                    LIMIT %s
                )
                UPDATE refresh_jobs j
                SET status = 'queued',
                    error = NULL,
                    started_at = NULL,
                    completed_at = NULL,
                    updated_at = NOW()
                FROM stale
                WHERE j.id = stale.id
                """,
                (str(age_minutes), max(1, int(limit))),
            )
            return int(cur.rowcount or 0)


_payload_cache = OrderedDict()
_payload_cache_lock = threading.Lock()
_PAYLOAD_CACHE_BYTES = 16 * 1024 * 1024


def read_json_table(table: str, key_value: str | None = None, *, limit: int | None = None) -> dict[str, dict[str, Any]]:
    """Validate a row's DB version before reusing its full JSON locally.

    No TTL or stale-data window: the version probe observes other writers.
    Cold/changed reads retain the original detail contract. Bounded memory,
    deep copies and a single-flight lock prevent cross-request mutations.
    """
    key = str(key_value or "").upper().strip()
    if not key or table not in {"market_snapshots", "research_reports", "pm_memos", "rule_outputs"} or not has_database():
        return _read_json_table_uncached(table, key_value, limit=limit)
    ensure_backend_schema()
    cache_key = (database_url(), table, key)
    with _payload_cache_lock:
        with db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(f"SELECT updated_at FROM {table} WHERE ticker = %s", (key,))
                row = cur.fetchone()
        if not row:
            _payload_cache.pop(cache_key, None)
            return {}
        version = row[0]
        cached = _payload_cache.get(cache_key)
        if version is not None and cached and cached[0] == version:
            _payload_cache.move_to_end(cache_key)
            return copy.deepcopy(cached[1])
        value = _read_json_table_uncached(table, key_value, limit=limit)
        size = len(json_dumps(value).encode())
        _payload_cache.pop(cache_key, None)
        if version is not None and value and size <= _PAYLOAD_CACHE_BYTES:
            while _payload_cache and (len(_payload_cache) >= 128 or
                    sum(item[2] for item in _payload_cache.values()) + size > _PAYLOAD_CACHE_BYTES):
                _payload_cache.popitem(last=False)
            _payload_cache[cache_key] = (version, copy.deepcopy(value), size)
        return value


def _read_json_table_uncached(table: str, key_value: str | None = None, *, limit: int | None = None) -> dict[str, dict[str, Any]]:
    """Read normalized JSON payload rows keyed by ticker/day.

    This gives the Streamlit UI a cheap way to hydrate from worker output
    without recomputing market data on every rerun.
    """
    allowed = {
        "market_snapshots": ("ticker", "updated_at"),
        "rule_outputs": ("ticker", "updated_at"),
        "pm_memos": ("ticker", "updated_at"),
        "research_reports": ("ticker", "updated_at"),
        "holdings": ("ticker", "updated_at"),
        "market_regime_daily": ("day", "updated_at"),
    }
    if table not in allowed:
        raise ValueError(f"Unsupported table: {table}")
    if not has_database():
        return {}
    ensure_backend_schema()
    key_column, order_column = allowed[table]
    source_tables = {"market_snapshots", "pm_memos", "research_reports", "market_regime_daily"}
    select_source = table in source_tables
    select_cols = (
        f"{key_column}, payload, source, {order_column}"
        if select_source
        else f"{key_column}, payload, {order_column}"
    )
    clean_key = str(key_value or "").upper().strip()
    rows: list[tuple[Any, ...]] = []
    with db_connection() as conn:
        with conn.cursor() as cur:
            if clean_key:
                cur.execute(
                    f"""
                    SELECT {select_cols}
                    FROM {table}
                    WHERE {key_column} = %s
                    """,
                    (clean_key,),
                )
            elif limit:
                cur.execute(
                    f"""
                    SELECT {select_cols}
                    FROM {table}
                    ORDER BY {order_column} DESC
                    LIMIT %s
                    """,
                    (int(limit),),
                )
            else:
                cur.execute(
                    f"""
                    SELECT {select_cols}
                    FROM {table}
                    ORDER BY {order_column} DESC
                    """
                )
            rows = cur.fetchall()
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        if select_source:
            key, payload, source, updated_at = row
        else:
            key, payload, updated_at = row
            source = None
        normalized_key = str(key or "").upper().strip()
        if not normalized_key:
            continue
        value = payload or {}
        if isinstance(value, dict):
            value = dict(value)
        else:
            value = {"value": value}
        if source is not None and not value.get("_source") and not value.get("source"):
            value["_source"] = source
        if updated_at is not None and not value.get("updated_at"):
            try:
                value["updated_at"] = updated_at.isoformat()
            except Exception:
                value["updated_at"] = str(updated_at)
        out[normalized_key] = value
    return out


def _pm_memo_text(payload: dict[str, Any] | None) -> str:
    """Return the first real memo thesis across supported payload shapes."""
    if not isinstance(payload, dict):
        return ""
    nested_pm = payload.get("pm") if isinstance(payload.get("pm"), dict) else {}
    bullets = payload.get("bullets") if isinstance(payload.get("bullets"), dict) else {}
    nested_bullets = nested_pm.get("bullets") if isinstance(nested_pm.get("bullets"), dict) else {}
    candidates = (
        payload.get("thesis"),
        nested_pm.get("thesis"),
        bullets.get("thesis"),
        nested_bullets.get("thesis"),
        payload.get("pm_narrative"),
        nested_pm.get("pm_narrative"),
        payload.get("dossier"),
    )
    placeholders = (
        "no generated pm thesis yet",
        "no thesis on file",
        "pm research has not produced",
    )
    for candidate in candidates:
        text = str(candidate or "").strip()
        if text and not text.lower().startswith(placeholders):
            return text
    return ""


def validate_pm_memo_payload(payload: dict[str, Any] | None, ticker: str = "") -> dict[str, Any]:
    """Reject blank/placeholder PM rows before they can replace durable content."""
    clean_ticker = str(ticker or "").upper().strip()
    if not isinstance(payload, dict):
        raise ValueError(f"PM memo payload for {clean_ticker or 'ticker'} must be an object")
    safe_payload = json_safe(payload)
    if not isinstance(safe_payload, dict) or not _pm_memo_text(safe_payload):
        raise ValueError(f"PM memo for {clean_ticker or 'ticker'} has no durable thesis")
    return safe_payload


def read_pm_memo(ticker: str) -> dict[str, Any]:
    """Read the durable PM memo row. Database errors intentionally propagate."""
    clean_ticker = str(ticker or "").upper().strip()
    if not clean_ticker or not has_database():
        return {}
    return (read_json_table("pm_memos", clean_ticker) or {}).get(clean_ticker, {}) or {}


def upsert_pm_memo(
    ticker: str,
    payload: dict[str, Any],
    *,
    source: str | None = None,
) -> dict[str, Any]:
    """Persist and read back one PM memo, returning only a verified DB revision.

    A generated memo is not considered saved until PostgreSQL returns the row and
    a second SELECT observes the exact revision id. This prevents session state
    from masquerading as durable storage and prevents blank initialization state
    from overwriting a previously valid memo.
    """
    clean_ticker = str(ticker or "").upper().strip()
    if not clean_ticker:
        raise ValueError("PM memo ticker is required")
    stored_payload = validate_pm_memo_payload(payload, clean_ticker)
    revision_id = uuid.uuid4().hex
    generated_at = str(stored_payload.get("_worker_generated_at") or utc_now_iso())
    stored_source = str(source or stored_payload.get("_source") or stored_payload.get("source") or "claude")
    stored_payload = {
        **stored_payload,
        "_revision_id": revision_id,
        "_worker_generated_at": generated_at,
        "_source": stored_source,
    }

    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO pm_memos (ticker, payload, source, generated_at, updated_at)
                VALUES (%s, %s::jsonb, %s, %s::timestamptz, NOW())
                ON CONFLICT (ticker) DO UPDATE
                    SET payload = EXCLUDED.payload,
                        source = EXCLUDED.source,
                        generated_at = EXCLUDED.generated_at,
                        updated_at = NOW()
                RETURNING payload, source, updated_at
                """,
                (clean_ticker, json_dumps(stored_payload), stored_source, generated_at),
            )
            returned = cur.fetchone()
            if not returned or not isinstance(returned[0], dict):
                raise RuntimeError(f"PostgreSQL did not acknowledge PM memo {clean_ticker}")
            if returned[0].get("_revision_id") != revision_id:
                raise RuntimeError(f"PM memo write acknowledgement mismatch for {clean_ticker}")
            cur.execute(
                """
                SELECT payload, source, updated_at
                FROM pm_memos
                WHERE ticker = %s
                """,
                (clean_ticker,),
            )
            verified = cur.fetchone()

    if not verified or not isinstance(verified[0], dict):
        raise RuntimeError(f"PM memo read-back failed for {clean_ticker}")
    verified_payload = dict(verified[0])
    if verified_payload.get("_revision_id") != revision_id:
        raise RuntimeError(f"PM memo read-back revision mismatch for {clean_ticker}")
    validate_pm_memo_payload(verified_payload, clean_ticker)
    verified_payload["_source"] = verified_payload.get("_source") or verified[1] or stored_source
    if verified[2] is not None:
        verified_payload["updated_at"] = (
            verified[2].isoformat() if hasattr(verified[2], "isoformat") else str(verified[2])
        )
    print(f"[pm-persistence] write_verified ticker={clean_ticker} revision={revision_id[:10]}")
    return verified_payload


def read_json_table_many(table: str, key_values: Iterable[str], *, maintenance: bool = False) -> dict[str, dict[str, Any]]:
    """Read normalized JSON payload rows for a specific key set."""
    allowed = {
        "market_snapshots": ("ticker", "updated_at"),
        "rule_outputs": ("ticker", "updated_at"),
        "pm_memos": ("ticker", "updated_at"),
        "research_reports": ("ticker", "updated_at"),
        "holdings": ("ticker", "updated_at"),
        "market_regime_daily": ("day", "updated_at"),
    }
    if table not in allowed:
        raise ValueError(f"Unsupported table: {table}")
    clean_keys = [
        str(key or "").upper().strip()
        for key in (key_values or [])
        if str(key or "").strip()
    ]
    clean_keys = list(dict.fromkeys(clean_keys))
    if not clean_keys or not has_database():
        return {}
    ensure_backend_schema()
    key_column, order_column = allowed[table]
    source_tables = {"market_snapshots", "pm_memos", "research_reports", "market_regime_daily"}
    select_source = table in source_tables
    select_cols = (
        f"{key_column}, payload, source, {order_column}"
        if select_source
        else f"{key_column}, payload, {order_column}"
    )
    if maintenance:
        # Project in Postgres, before bytes cross the network. Retain an explicit
        # existence marker so an empty-but-present report is not treated as missing.
        fields = {
            "research_reports": ("_worker_generated_at", "generated_at", "_rule_action", "_earnings_date", "_fundamentals_fingerprint", "_market_price"),
            "market_snapshots": ("price", "last", "security_profile"),
            "rule_outputs": ("action", "decision_receipt"),
        }
        if table not in fields:
            raise ValueError("Unsupported maintenance projection")
        pairs = ", ".join("'%s', payload->'%s'" % (key, key) for key in fields[table])
        projection = "jsonb_build_object('_maintenance_exists', true, " + pairs + ")"
        if table == "market_snapshots":
            projection = "jsonb_build_object('_maintenance_exists', true, 'price', payload->'price', 'last', payload->'last', 'security_profile', jsonb_build_object(" + ", ".join("'%s', payload->'security_profile'->'%s'" % (key, key) for key in ("earnings_date", "debt_to_equity", "earnings_growth", "revenue_growth")) + "))"
        elif table == "rule_outputs":
            projection = "jsonb_build_object('_maintenance_exists', true, 'action', payload->'action', 'decision_receipt', jsonb_build_object('action', payload->'decision_receipt'->'action'))"
        if table == "research_reports":
            # Preserve the existing fallback/error marker semantics without
            # transferring the potentially large dossier/PM research documents.
            false_values = "('null'::jsonb, '{}'::jsonb, '[]'::jsonb, '" + chr(34) * 2 + "'::jsonb, 'false'::jsonb, '0'::jsonb)"
            text = "lower((CASE WHEN payload->'dossier' IS NOT NULL AND payload->'dossier' NOT IN " + false_values + " THEN payload->'dossier' ELSE COALESCE(payload->'pm','{}'::jsonb) END)::text)"
            incomplete = "(" + " OR ".join("strpos(" + text + ", '" + marker + "') > 0" for marker in ("rules fallback", "claude pm research did not complete", "identity guard rejected")) + ")"
            valid = "(jsonb_typeof(payload->'dossier') = 'object' AND strpos(lower(COALESCE(payload->'dossier'->>'_source','')), 'claude') > 0 AND COALESCE(payload->'dossier'->'dossier','null'::jsonb) NOT IN ('null'::jsonb, '{}'::jsonb, '[]'::jsonb, '\"\"'::jsonb, 'false'::jsonb, '0'::jsonb))"
            projection += " || jsonb_build_object('_maintenance_incomplete', " + incomplete + " AND NOT COALESCE(" + valid + ", false))"
        select_cols = select_cols.replace("payload", projection + " AS payload", 1)
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {select_cols}
                FROM {table}
                WHERE {key_column} = ANY(%s)
                """,
                (clean_keys,),
            )
            rows = cur.fetchall()
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        if select_source:
            key, payload, source, updated_at = row
        else:
            key, payload, updated_at = row
            source = None
        normalized_key = str(key or "").upper().strip()
        if not normalized_key:
            continue
        value = payload or {}
        if isinstance(value, dict):
            value = dict(value)
        else:
            value = {"value": value}
        if source is not None and not value.get("_source") and not value.get("source"):
            value["_source"] = source
        if updated_at is not None and not value.get("updated_at"):
            try:
                value["updated_at"] = updated_at.isoformat()
            except Exception:
                value["updated_at"] = str(updated_at)
        out[normalized_key] = value
    return out


def read_json_tables(tables: Iterable[str], key_value: str | None = None) -> dict[str, dict[str, dict[str, Any]]]:
    """Read several normalized payload tables with one small helper call."""
    return {str(table): read_json_table(str(table), key_value) for table in tables}


def claim_next_job(worker_name: str = "worker", job_types: Iterable[str] | None = None) -> dict[str, Any] | None:
    allowed_job_types = []
    for raw_type in job_types or []:
        clean_type = str(raw_type or "").strip()
        if not clean_type:
            continue
        if clean_type not in JOB_TYPES:
            raise ValueError(f"Unknown job_type: {clean_type}")
        allowed_job_types.append(clean_type)
    type_filter = "AND job_type = ANY(%s)" if allowed_job_types else ""
    params: list[Any] = []
    if allowed_job_types:
        params.append(allowed_job_types)
    params.append(worker_name)
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                WITH next_job AS (
                    SELECT id
                    FROM refresh_jobs
                    WHERE status = 'queued'
                      {type_filter}
                    ORDER BY priority ASC, created_at ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                UPDATE refresh_jobs j
                SET status = 'running',
                    attempts = attempts + 1,
                    started_at = COALESCE(started_at, NOW()),
                    updated_at = NOW(),
                    requested_by = COALESCE(requested_by, %s)
                FROM next_job
                WHERE j.id = next_job.id
                RETURNING j.id, j.job_type, j.ticker, j.payload, j.attempts
                """,
                tuple(params),
            )
            row = cur.fetchone()
    if not row:
        return None
    return {
        "id": str(row[0]),
        "job_type": row[1],
        "ticker": row[2],
        "payload": row[3] or {},
        "attempts": row[4],
    }


def complete_job(job_id: str, result: dict[str, Any] | None = None) -> None:
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE refresh_jobs
                SET status = 'succeeded',
                    result = %s::jsonb,
                    error = NULL,
                    completed_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s
                """,
                (json_dumps(result or {}), job_id),
            )


def fail_job(job_id: str, error: str, result: dict[str, Any] | None = None) -> None:
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE refresh_jobs
                SET status = 'failed',
                    result = %s::jsonb,
                    error = %s,
                    completed_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s
                """,
                (json_dumps(result or {}), str(error)[:1000], job_id),
            )


def record_independent_claude(ticker, value):
    """Durable Streamlit-generated pair; same immutable shape as worker saves."""
    if not has_database():
        return False
    ensure_backend_schema()
    import claude_assessment
    with db_connection() as conn:
        with conn.cursor() as cur:
            claude_assessment.record(cur, ticker, {"dossier": {"independent_assessment": value}}, json_dumps)
    return bool(value.get("status") == "ready")


def upsert_json_table(table: str, key_column: str, key_value: str, payload: dict[str, Any], *, source: str | None = None) -> None:
    allowed = {
        "market_snapshots",
        "rule_outputs",
        "research_reports",
        "holdings",
        "market_regime_daily",
    }
    if table not in allowed:
        raise ValueError(f"Unsupported table: {table}")
    ensure_backend_schema()
    with db_connection() as conn:
        with conn.cursor() as cur:
            if table == "market_regime_daily":
                cur.execute(
                    """
                    INSERT INTO market_regime_daily (day, payload, source, generated_at, updated_at)
                    VALUES (%s::date, %s::jsonb, %s, NOW(), NOW())
                    ON CONFLICT (day) DO UPDATE
                        SET payload = EXCLUDED.payload,
                            source = EXCLUDED.source,
                            generated_at = EXCLUDED.generated_at,
                            updated_at = NOW()
                    """,
                    (key_value, json_dumps(payload), source),
                )
                return
            if table == "market_snapshots":
                cur.execute(
                    """
                    INSERT INTO market_snapshots (ticker, payload, source, as_of, updated_at)
                    VALUES (%s, %s::jsonb, %s, NOW(), NOW())
                    ON CONFLICT (ticker) DO UPDATE
                        SET payload = EXCLUDED.payload,
                            source = EXCLUDED.source,
                            as_of = EXCLUDED.as_of,
                            updated_at = NOW()
                    """,
                    (str(key_value).upper(), json_dumps(payload), source or "worker"),
                )
                return
            if table == "rule_outputs":
                trigger_text = payload.get("trigger_summary") or payload.get("trigger")
                if isinstance(trigger_text, (dict, list)):
                    trigger_text = json.dumps(json_safe(trigger_text), sort_keys=True)
                invalidation_text = payload.get("invalidation") or payload.get("risk")
                if isinstance(invalidation_text, (dict, list)):
                    invalidation_text = json.dumps(json_safe(invalidation_text), sort_keys=True)
                cur.execute(
                    """
                    INSERT INTO rule_outputs
                        (ticker, action, trigger_text, invalidation_text,
                         setup_type, confidence, payload, market_updated_at, updated_at)
                    VALUES
                        (%s, %s, %s, %s, %s, %s, %s::jsonb, NOW(), NOW())
                    ON CONFLICT (ticker) DO UPDATE
                        SET action = EXCLUDED.action,
                            trigger_text = EXCLUDED.trigger_text,
                            invalidation_text = EXCLUDED.invalidation_text,
                            setup_type = EXCLUDED.setup_type,
                            confidence = EXCLUDED.confidence,
                            payload = EXCLUDED.payload,
                            market_updated_at = EXCLUDED.market_updated_at,
                            updated_at = NOW()
                    """,
                    (
                        str(key_value).upper(),
                        payload.get("action"),
                        trigger_text,
                        invalidation_text,
                        payload.get("setup_type") or payload.get("state"),
                        payload.get("confidence") or payload.get("setup_score"),
                        json_dumps(payload),
                    ),
                )
                return
            if table == "holdings":
                cur.execute(
                    """
                    INSERT INTO holdings (ticker, payload, updated_at)
                    VALUES (%s, %s::jsonb, NOW())
                    ON CONFLICT (ticker) DO UPDATE
                        SET payload = EXCLUDED.payload,
                            updated_at = NOW()
                    """,
                    (str(key_value).upper(), json_dumps(payload)),
                )
                return
            cur.execute(
                f"""
                INSERT INTO {table} ({key_column}, payload, source, generated_at, updated_at)
                VALUES (%s, %s::jsonb, %s, NOW(), NOW())
                ON CONFLICT ({key_column}) DO UPDATE
                    SET payload = EXCLUDED.payload,
                        source = EXCLUDED.source,
                        generated_at = EXCLUDED.generated_at,
                        updated_at = NOW()
                """,
                (key_value, json_dumps(payload), source),
            )
            if table == "research_reports":
                import claude_assessment
                claude_assessment.record(cur, key_value, payload, json_dumps)


def reserve_research_generation(ticker: str | None = None) -> dict[str, Any]:
    """Atomically cap full-report attempts across workers, including failures.

    With no ticker, return queue eligibility without reserving a slot.
    Reservations are deliberately not refunded: a timeout may still be billed.
    The UTC daily limit is a report count, not a dollar spending guarantee.
    """
    daily_limit = max(0, int(os.environ.get("RESEARCH_DAILY_REPORT_LIMIT", "6")))
    cooldown_hours = max(24, int(os.environ.get("RESEARCH_COOLDOWN_HOURS", "24")))
    with db_connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(726194203)")
                cur.execute("""CREATE TABLE IF NOT EXISTS research_generation_budget (
                    id BIGSERIAL PRIMARY KEY, ticker TEXT NOT NULL,
                    reserved_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")
                cur.execute("CREATE INDEX IF NOT EXISTS research_generation_budget_time ON research_generation_budget (reserved_at)")
                cur.execute("""SELECT COUNT(*) FROM research_generation_budget
                    WHERE reserved_at >= date_trunc('day', NOW() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'""")
                used = cur.fetchone()[0]
                if ticker is None:
                    cur.execute("""SELECT DISTINCT ticker FROM research_generation_budget
                        WHERE reserved_at > NOW() - (%s * INTERVAL '1 hour')""", (cooldown_hours,))
                    return {"remaining": max(0, daily_limit - used),
                            "cooldown_tickers": [row[0] for row in cur.fetchall()]}
                if used >= daily_limit:
                    return {"allowed": False, "reason": "Daily research report limit reached"}
                cur.execute("""SELECT 1 FROM research_generation_budget
                    WHERE ticker = %s AND reserved_at > NOW() - (%s * INTERVAL '1 hour') LIMIT 1""",
                    (ticker.upper().strip(), cooldown_hours))
                if cur.fetchone():
                    return {"allowed": False, "reason": "Stock research refresh cooling down"}
                cur.execute("INSERT INTO research_generation_budget (ticker) VALUES (%s)",
                            (ticker.upper().strip(),))
    return {"allowed": True}
