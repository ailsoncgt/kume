from __future__ import annotations

import json

from django.conf import settings


class StoreVerificationError(Exception):
    pass


class StoreUnavailable(StoreVerificationError):
    pass


class StoreInvalidPurchase(StoreVerificationError):
    pass


def verify_signed_transaction(signed_transaction: str) -> dict:
    """Verify an Apple StoreKit 2 signed transaction and return decoded fields.

    In `STORE_FAKE_VERIFY=true` mode the input is `fake-apple:<json>`. In
    production the official `app-store-server-library` SignedDataVerifier is
    used with root certificates from `APPLE_ROOT_CERTS_PATH`.
    """
    if settings.STORE_FAKE_VERIFY:
        if not isinstance(signed_transaction, str) or not signed_transaction.startswith("fake-apple:"):
            raise StoreInvalidPurchase("signed_transaction inválido.")
        try:
            data = json.loads(signed_transaction[len("fake-apple:") :])
        except ValueError as exc:
            raise StoreInvalidPurchase("signed_transaction inválido.") from exc
        if not isinstance(data, dict):
            raise StoreInvalidPurchase("signed_transaction inválido.")
        return data

    if not settings.APPLE_ENABLED:
        raise StoreUnavailable("App Store não configurada.")
    try:
        from appstoreserverlibrary.models.Environment import Environment
        from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier

        certs_path = getattr(settings, "APPLE_ROOT_CERTS_PATH", "")
        if not certs_path:
            raise StoreUnavailable("APPLE_ROOT_CERTS_PATH não configurado.")
        with open(certs_path, "rb") as handle:
            root_certificates = [handle.read()]
        environment = Environment.PRODUCTION if settings.APPLE_ENVIRONMENT == "production" else Environment.SANDBOX
        app_apple_id = int(settings.APPLE_APP_APPLE_ID) if settings.APPLE_APP_APPLE_ID else None
        verifier = SignedDataVerifier(root_certificates, True, environment, settings.APPLE_BUNDLE_ID, app_apple_id)
        decoded = verifier.verify_and_decode_transaction(signed_transaction)
        return decoded.__dict__
    except StoreVerificationError:
        raise
    except Exception as exc:
        raise StoreInvalidPurchase("Não foi possível validar a transação da App Store.") from exc


def verify_signed_payload(signed_payload: str) -> dict:
    """Verify an App Store Server Notification V2 signedPayload."""
    if settings.STORE_FAKE_VERIFY:
        if not isinstance(signed_payload, str) or not signed_payload.startswith("fake-apple:"):
            raise StoreInvalidPurchase("signedPayload inválido.")
        try:
            data = json.loads(signed_payload[len("fake-apple:") :])
        except ValueError as exc:
            raise StoreInvalidPurchase("signedPayload inválido.") from exc
        if not isinstance(data, dict):
            raise StoreInvalidPurchase("signedPayload inválido.")
        return data

    if not settings.APPLE_ENABLED:
        raise StoreUnavailable("App Store não configurada.")
    try:
        from appstoreserverlibrary.models.Environment import Environment
        from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier

        certs_path = getattr(settings, "APPLE_ROOT_CERTS_PATH", "")
        if not certs_path:
            raise StoreUnavailable("APPLE_ROOT_CERTS_PATH não configurado.")
        with open(certs_path, "rb") as handle:
            root_certificates = [handle.read()]
        environment = Environment.PRODUCTION if settings.APPLE_ENVIRONMENT == "production" else Environment.SANDBOX
        app_apple_id = int(settings.APPLE_APP_APPLE_ID) if settings.APPLE_APP_APPLE_ID else None
        verifier = SignedDataVerifier(root_certificates, True, environment, settings.APPLE_BUNDLE_ID, app_apple_id)
        decoded = verifier.verify_and_decode_notification(signed_payload)
        return decoded.__dict__
    except StoreVerificationError:
        raise
    except Exception as exc:
        raise StoreInvalidPurchase("Não foi possível validar a notificação da App Store.") from exc
