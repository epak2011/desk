"""Fail-closed email delivery adapter for the notification worker."""

from __future__ import annotations

import json
import os
import ssl
import certifi
import urllib.error
import urllib.request
from dataclasses import dataclass


class DeliveryError(RuntimeError):
    pass


@dataclass(frozen=True)
class DeliveryConfig:
    enabled: bool
    api_key: str
    from_email: str

    @property
    def ready(self) -> bool:
        return self.enabled and bool(self.api_key and self.from_email)


def config_from_env() -> DeliveryConfig:
    enabled = os.environ.get("NOTIFICATIONS_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}
    return DeliveryConfig(
        enabled=enabled,
        api_key=os.environ.get("RESEND_API_KEY", "").strip(),
        from_email=os.environ.get("NOTIFICATION_FROM_EMAIL", "").strip(),
    )


def send_email(*, recipient: str, subject: str, html: str, config: DeliveryConfig | None = None, text: str | None = None, idempotency_key: str | None = None) -> str:
    settings = config or config_from_env()
    if not settings.ready:
        raise DeliveryError("Email delivery is disabled or incompletely configured.")
    if "@" not in str(recipient or ""):
        raise DeliveryError("Recipient email is invalid.")
    request = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps({
            "from": settings.from_email,
            "to": [recipient],
            "subject": subject,
            "html": html,
            **({"text": text} if text else {}),
        }).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {settings.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "TradingDesk/1.0 (+https://tradingdeskinvestments.lovable.app)",
            **({"Idempotency-Key": idempotency_key} if idempotency_key else {}),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15, context=ssl.create_default_context(cafile=certifi.where())) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Classify only known error identifiers; never log provider bodies, addresses or keys.
        reason = ""
        try:
            detail = json.loads(exc.read(8192).decode("utf-8"))
            if detail.get("cloudflare_error") is True and detail.get("error_code") == 1010:
                reason = ", client signature blocked"
            elif detail.get("name") in {"validation_error", "restricted_api_key", "invalid_api_key", "missing_api_key", "rate_limit_exceeded"}:
                reason = ", " + detail["name"]
        except Exception:
            pass
        raise DeliveryError(f"Email provider rejected the request ({exc.code}{reason}).") from None
    except Exception:
        raise DeliveryError("Email provider is temporarily unavailable.") from None
    provider_id = str(payload.get("id") or "").strip()
    if not provider_id:
        raise DeliveryError("Email provider returned no delivery ID.")
    return provider_id
