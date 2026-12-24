"""Firebase Admin integration: ID token verification and account deletion.

Lazy initialization (never at import time). Supports a deterministic fake mode
for the automated test suite (`FIREBASE_AUTH_FAKE=true`).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
from pathlib import Path

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


class FirebaseTokenError(Exception):
    """Token is missing/invalid/expired/revoked -> 401."""


class FirebaseUnavailable(Exception):
    """Firebase could not be reached or is not configured -> 503."""


def _fake_verify(token: str) -> dict:
    if not token.startswith("fake:"):
        raise FirebaseTokenError("Token fake inválido.")
    parts = token.split(":", 2)
    if len(parts) < 3:
        raise FirebaseTokenError("Token fake malformado.")
    try:
        padding = "=" * (-len(parts[2]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(parts[2] + padding))
    except Exception as exc:
        raise FirebaseTokenError("Token fake malformado.") from exc
    if not isinstance(claims, dict) or not claims.get("uid"):
        raise FirebaseTokenError("Token fake sem uid.")
    return claims


def _load_credentials():
    import firebase_admin
    from firebase_admin import credentials

    try:
        firebase_admin.get_app()
        return
    except ValueError:
        pass

    raw = (settings.FIREBASE_SERVICE_ACCOUNT_JSON or "").strip()
    file_path = (settings.FIREBASE_SERVICE_ACCOUNT_FILE or "").strip()
    try:
        if raw:
            info = json.loads(raw)
            cred = credentials.Certificate(info)
        elif file_path and Path(file_path).is_file():
            cred = credentials.Certificate(file_path)
        else:
            raise FirebaseUnavailable("Firebase não configurado (FIREBASE_SERVICE_ACCOUNT_JSON/FILE).")
        firebase_admin.initialize_app(cred)
    except FirebaseUnavailable:
        raise
    except Exception as exc:
        raise FirebaseUnavailable("Falha ao inicializar o Firebase Admin.") from exc


def verify_id_token(token: str) -> dict:
    if settings.FIREBASE_AUTH_FAKE:
        return _fake_verify(token)

    digest = hashlib.sha256(token.encode()).hexdigest()
    cache_key = f"firebase:verified:{digest}"
    cached = cache.get(cache_key)
    if isinstance(cached, dict):
        return cached

    _load_credentials()
    from firebase_admin import auth as fb_auth
    from firebase_admin import exceptions as fb_exceptions

    try:
        claims = fb_auth.verify_id_token(
            token,
            check_revoked=bool(settings.FIREBASE_CHECK_REVOKED),
            clock_skew_seconds=60,
        )
    except (
        fb_auth.InvalidIdTokenError,
        fb_auth.ExpiredIdTokenError,
        fb_auth.RevokedIdTokenError,
        fb_auth.UserDisabledError,
    ) as exc:
        raise FirebaseTokenError("Token inválido, expirado ou revogado.") from exc
    except fb_auth.CertificateFetchError as exc:
        raise FirebaseUnavailable("Não foi possível validar o token no Firebase.") from exc
    except fb_exceptions.FirebaseError as exc:
        logger.warning("Firebase verify_id_token failed: %s", type(exc).__name__)
        raise FirebaseUnavailable("Não foi possível validar o token no Firebase.") from exc
    except Exception as exc:  # network errors from google auth libs
        logger.warning("Firebase verify_id_token error: %s", type(exc).__name__)
        raise FirebaseUnavailable("Não foi possível validar o token no Firebase.") from exc

    ttl = max(1, int(settings.FIREBASE_VERIFY_CACHE_TTL))
    exp = claims.get("exp")
    if exp:
        ttl = max(1, min(ttl, int(exp) - int(__import__("time").time())))
    cache.set(cache_key, claims, timeout=ttl)
    return claims


def delete_user(uid: str) -> None:
    if settings.FIREBASE_AUTH_FAKE:
        return
    _load_credentials()
    from firebase_admin import auth as fb_auth

    try:
        fb_auth.delete_user(uid)
    except fb_auth.UserNotFoundError:
        return
    except Exception as exc:
        raise FirebaseUnavailable("Falha ao excluir usuário no Firebase.") from exc


def revoke_refresh_tokens(uid: str) -> None:
    if settings.FIREBASE_AUTH_FAKE:
        return
    _load_credentials()
    from firebase_admin import auth as fb_auth

    try:
        fb_auth.revoke_refresh_tokens(uid)
    except fb_auth.UserNotFoundError:
        return
    except Exception as exc:
        raise FirebaseUnavailable("Falha ao revogar tokens no Firebase.") from exc
