from __future__ import annotations

import json

from django.conf import settings


class GooglePlayError(Exception):
    pass


class GooglePlayUnavailable(GooglePlayError):
    pass


class GooglePlayInvalidPurchase(GooglePlayError):
    pass


def verify_purchase(purchase_token: str) -> dict:
    """Fetch the current subscription state from Google Play.

    Returns a dict with at least:
      purchaseToken, productId, obfuscatedExternalAccountId, subscriptionState,
      expiryTime (RFC3339 or epoch ms), acknowledgementState (optional).

    In `STORE_FAKE_VERIFY=true`, purchase_token must be `fake-google:<json>`.
    """
    if settings.STORE_FAKE_VERIFY:
        if not isinstance(purchase_token, str) or not purchase_token.startswith("fake-google:"):
            raise GooglePlayInvalidPurchase("purchase_token inválido.")
        try:
            data = json.loads(purchase_token[len("fake-google:") :])
        except ValueError as exc:
            raise GooglePlayInvalidPurchase("purchase_token inválido.") from exc
        if not isinstance(data, dict):
            raise GooglePlayInvalidPurchase("purchase_token inválido.")
        data.setdefault("purchaseToken", purchase_token)
        return data

    if not settings.GOOGLE_PLAY_ENABLED:
        raise GooglePlayUnavailable("Google Play não configurado.")
    try:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        info = json.loads(settings.GOOGLE_PLAY_SERVICE_ACCOUNT_JSON)
        credentials = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/androidpublisher"]
        )
        service = build("androidpublisher", "v3", credentials=credentials, cache_discovery=False)
        response = (
            service.purchases()
            .subscriptionsv2()
            .get(packageName=settings.GOOGLE_PLAY_PACKAGE_NAME, token=purchase_token)
            .execute()
        )
        line_items = response.get("lineItems") or [{}]
        first = line_items[0]
        expiry = first.get("expiryTime")
        return {
            "purchaseToken": purchase_token,
            "productId": first.get("productId"),
            "basePlanId": first.get("offerDetails", {}).get("basePlanId") if isinstance(first.get("offerDetails"), dict) else first.get("basePlanId"),
            "obfuscatedExternalAccountId": response.get("externalAccountIdentifiers", {}).get("obfuscatedExternalAccountId")
            if isinstance(response.get("externalAccountIdentifiers"), dict)
            else response.get("obfuscatedExternalAccountId"),
            "subscriptionState": response.get("subscriptionState"),
            "expiryTime": expiry,
            "acknowledgementState": response.get("acknowledgementState"),
            "raw": response,
        }
    except GooglePlayError:
        raise
    except Exception as exc:
        raise GooglePlayUnavailable("Não foi possível consultar o Google Play.") from exc


def acknowledge_purchase(purchase_token: str) -> dict:
    """Acknowledge a pending Play subscription purchase."""
    if settings.STORE_FAKE_VERIFY:
        return {"ok": True}
    raise GooglePlayUnavailable("Acknowledge do Google Play não configurado.")


def verify_pubsub_token(token: str) -> dict:
    """Verify a Pub/Sub push OIDC token. Fake mode accepts any non-empty token."""
    if settings.STORE_FAKE_VERIFY:
        return {"email": settings.GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL or "fake@kume.app", "email_verified": True}
    if not settings.GOOGLE_PUBSUB_AUDIENCE or not settings.GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL:
        raise GooglePlayUnavailable("Pub/Sub não configurado.")
    try:
        from google.auth.transport import requests as google_requests
        from google.oauth2 import id_token

        claims = id_token.verify_oauth2_token(token, google_requests.Request(), settings.GOOGLE_PUBSUB_AUDIENCE)
        email = str(claims.get("email") or "").lower()
        if email != settings.GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL.lower() or not claims.get("email_verified", False):
            raise GooglePlayInvalidPurchase("Token OIDC de service account inesperado.")
        return claims
    except GooglePlayError:
        raise
    except Exception as exc:
        raise GooglePlayInvalidPurchase("Token OIDC do Pub/Sub inválido.") from exc
