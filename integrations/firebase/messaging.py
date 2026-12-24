from __future__ import annotations

import logging

from django.conf import settings

logger = logging.getLogger(__name__)


def send_push(registration_id: str, title: str, body: str, data: dict | None = None) -> dict:
    """Send one FCM notification. Never raises; returns a delivery result."""
    if settings.FIREBASE_AUTH_FAKE or not settings.FIREBASE_SERVICE_ACCOUNT_JSON and not settings.FIREBASE_SERVICE_ACCOUNT_FILE:
        logger.info("Push (fake/unconfigured) to %s: %s", registration_id[:12], title)
        return {"ok": True, "fake": True, "invalid_token": False}

    try:
        from firebase_admin import messaging

        from integrations.firebase.auth import _load_credentials

        _load_credentials()
        payload = {str(k): str(v) for k, v in (data or {}).items()}
        message = messaging.Message(
            token=registration_id,
            notification=messaging.Notification(title=title, body=body),
            data=payload,
        )
        messaging.send(message)
        return {"ok": True, "invalid_token": False}
    except Exception as exc:
        name = type(exc).__name__
        if name == "UnregisteredError" or name == "InvalidArgumentError":
            return {"ok": False, "invalid_token": True, "error": name}
        logger.warning("Push send failed: %s", name)
        return {"ok": False, "invalid_token": False, "error": name}
