from __future__ import annotations

import base64
import json
from datetime import datetime, timezone

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone as dj_timezone
from django.utils.dateparse import parse_datetime

from accounts.services import build_billing_ids
from core.exceptions import DomainError, service_unavailable, validation_error
from core.services import emit_event
from integrations.appstore.verifier import (
    StoreInvalidPurchase,
    StoreUnavailable,
    verify_signed_payload,
    verify_signed_transaction,
)
from integrations.googleplay import verifier as google_verifier
from integrations.googleplay.verifier import (
    GooglePlayInvalidPurchase,
    GooglePlayUnavailable,
)
from subscriptions.models import (
    ACTIVE_SUBSCRIPTION_STATUSES,
    ENTITLEMENT_KEYS,
    Plan,
    PurchaseEvent,
    StoreProduct,
    Subscription,
)

APPLE_ACTIVE_TYPES = {"SUBSCRIBED", "DID_RENEW", "OFFER_REDEEMED", "RENEWAL_EXTENDED"}
APPLE_EXPIRED_TYPES = {"EXPIRED", "GRACE_PERIOD_EXPIRED"}
APPLE_REVOKED_TYPES = {"REFUND", "REVOKE"}


def _to_datetime(value):
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)) or str(value).isdigit():
            number = int(value)
            if number > 10_000_000_000:
                number = number / 1000
            return datetime.fromtimestamp(number, tz=timezone.utc)
    except (TypeError, ValueError, OSError, OverflowError):
        return None
    dt = parse_datetime(str(value))
    if dt is None:
        return None
    if dj_timezone.is_naive(dt):
        dt = dj_timezone.make_aware(dt, timezone.utc)
    return dt


def _active_queryset(user, now=None):
    now = now or dj_timezone.now()
    return Subscription.objects.filter(
        user=user,
        status__in=ACTIVE_SUBSCRIPTION_STATUSES,
    ).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))


def get_effective_entitlements(user) -> dict:
    active = list(_active_queryset(user).select_related("plan"))
    keys = set()
    for subscription in active:
        if subscription.plan:
            for key in subscription.plan.entitlements or []:
                if key in ENTITLEMENT_KEYS:
                    keys.add(key)
    return {key: key in keys for key in ENTITLEMENT_KEYS}


def has_entitlement(user, code: str) -> bool:
    if code not in ENTITLEMENT_KEYS:
        return False
    return bool(get_effective_entitlements(user).get(code))


def get_entitlements_payload(user) -> dict:
    now = dj_timezone.now()
    active = list(_active_queryset(user, now).select_related("plan").order_by("-expires_at"))
    entitlements = get_effective_entitlements(user)
    plan = None
    expires_at = None
    if active:
        first_with_plan = next((sub for sub in active if sub.plan_id), None)
        if first_with_plan:
            plan = {"code": first_with_plan.plan.code, "name": first_with_plan.plan.name}
        dates = [sub.expires_at for sub in active if sub.expires_at]
        expires_at = max(dates) if dates else None
    return {
        "is_premium": bool(active),
        "plan": plan,
        "expires_at": expires_at,
        "entitlements": entitlements,
    }


def serialize_subscription(subscription: Subscription) -> dict:
    return {
        "id": str(subscription.id),
        "provider": subscription.provider,
        "product_id": subscription.product_id,
        "base_plan_id": subscription.base_plan_id,
        "plan": {"code": subscription.plan.code, "name": subscription.plan.name} if subscription.plan else None,
        "status": subscription.status,
        "expires_at": subscription.expires_at,
        "auto_renew": subscription.auto_renew,
        "environment": subscription.environment,
    }


def _find_plan_for_store_product(provider: str, product_id: str, base_plan_id: str = ""):
    qs = StoreProduct.objects.filter(provider=provider, product_id=product_id, is_active=True, plan__is_active=True).select_related("plan")
    if provider == StoreProduct.PROVIDER_GOOGLE_PLAY:
        sample = qs.filter(Q(base_plan_id=base_plan_id) | Q(base_plan_id="")).order_by("-base_plan_id").first()
    else:
        sample = qs.first()
    if sample is None:
        raise validation_error("Produto não pertence a um plano Kume ativo.", {"product_id": ["SKU não reconhecido."]})
    return sample


def _upsert_subscription(user, **fields):
    provider = fields["provider"]
    original_transaction_id = fields.get("original_transaction_id") or ""
    purchase_token = fields.get("purchase_token") or ""
    existing = None
    if original_transaction_id:
        existing = Subscription.objects.filter(provider=provider, original_transaction_id=original_transaction_id).first()
    if existing is None and purchase_token:
        existing = Subscription.objects.filter(provider=provider, purchase_token=purchase_token).first()
    if existing is not None and existing.user_id != user.id:
        raise validation_error("Esta compra está vinculada a outra conta.", {"purchase_token": ["Compra de outro usuário."]})
    if existing is None:
        return Subscription.objects.create(user=user, **fields)
    for key, value in fields.items():
        setattr(existing, key, value)
    existing.save()
    return existing


def _verify_apple(user, payload: dict) -> Subscription:
    signed = payload.get("signed_transaction") or payload.get("signedTransaction")
    if not isinstance(signed, str) or not signed:
        raise validation_error("`signed_transaction` obrigatório.", {"signed_transaction": ["Este campo é obrigatório."]})
    try:
        decoded = verify_signed_transaction(signed)
    except StoreInvalidPurchase as exc:
        raise validation_error("Transação da App Store inválida.", {"signed_transaction": [str(exc)]}) from exc
    except StoreUnavailable as exc:
        raise service_unavailable("App Store indisponível no momento.") from exc
    billing = build_billing_ids(user)
    token = str(decoded.get("appAccountToken") or decoded.get("app_account_token") or "").lower()
    if token != billing["app_account_token"].lower():
        raise validation_error(
            "A compra não pertence ao usuário autenticado.",
            {"app_account_token": ["appAccountToken não corresponde ao usuário."]},
        )
    product_id = decoded.get("productId") or decoded.get("product_id")
    if not product_id:
        raise validation_error("Transação sem productId.", {"productId": ["Obrigatório."]})
    plan = _find_plan_for_store_product(StoreProduct.PROVIDER_APP_STORE, str(product_id)).plan
    original_id = str(decoded.get("originalTransactionId") or decoded.get("original_transaction_id") or decoded.get("transactionId") or "")
    if not original_id:
        raise validation_error("Transação sem originalTransactionId.", {"originalTransactionId": ["Obrigatório."]})
    expires_at = _to_datetime(decoded.get("expiresDate") or decoded.get("expires_date"))
    if expires_at is None:
        raise validation_error("Transação sem expiresDate.", {"expiresDate": ["Obrigatório."]})
    environment = str(decoded.get("environment") or settings.APPLE_ENVIRONMENT).lower()
    status = Subscription.STATUS_ACTIVE if expires_at > dj_timezone.now() else Subscription.STATUS_EXPIRED
    subscription = _upsert_subscription(
        user,
        provider=StoreProduct.PROVIDER_APP_STORE,
        product_id=str(product_id),
        base_plan_id="",
        plan=plan,
        purchase_token="",
        original_transaction_id=original_id,
        status=status,
        expires_at=expires_at,
        auto_renew=bool(decoded.get("autoRenewStatus", True)),
        environment=environment,
        latest_event_at=dj_timezone.now(),
        raw=decoded,
    )
    return subscription


def _map_google_state(raw_state) -> str:
    state = str(raw_state or "").strip().upper()
    mapping = {
        "SUBSCRIPTION_STATE_ACTIVE": Subscription.STATUS_ACTIVE,
        "ACTIVE": Subscription.STATUS_ACTIVE,
        "SUBSCRIPTION_STATE_IN_GRACE_PERIOD": Subscription.STATUS_GRACE,
        "IN_GRACE_PERIOD": Subscription.STATUS_GRACE,
        "GRACE": Subscription.STATUS_GRACE,
        "SUBSCRIPTION_STATE_ON_HOLD": Subscription.STATUS_ON_HOLD,
        "ON_HOLD": Subscription.STATUS_ON_HOLD,
        "SUBSCRIPTION_STATE_PAUSED": Subscription.STATUS_PAUSED,
        "PAUSED": Subscription.STATUS_PAUSED,
        "SUBSCRIPTION_STATE_EXPIRED": Subscription.STATUS_EXPIRED,
        "EXPIRED": Subscription.STATUS_EXPIRED,
        "SUBSCRIPTION_STATE_CANCELED": Subscription.STATUS_ACTIVE,
        "CANCELED": Subscription.STATUS_ACTIVE,
        "SUBSCRIPTION_STATE_PENDING": Subscription.STATUS_PENDING,
        "PENDING": Subscription.STATUS_PENDING,
        "SUBSCRIPTION_STATE_PENDING_PURCHASE_CANCELED": Subscription.STATUS_PENDING,
    }
    return mapping.get(state, Subscription.STATUS_PENDING)


def _verify_google(user, payload: dict) -> Subscription:
    purchase_token = payload.get("purchase_token") or payload.get("purchaseToken")
    if not isinstance(purchase_token, str) or not purchase_token:
        raise validation_error("`purchase_token` obrigatório.", {"purchase_token": ["Este campo é obrigatório."]})
    try:
        decoded = google_verifier.verify_purchase(purchase_token)
    except GooglePlayInvalidPurchase as exc:
        raise validation_error("Compra do Google Play inválida.", {"purchase_token": [str(exc)]}) from exc
    except GooglePlayUnavailable as exc:
        raise service_unavailable("Google Play indisponível no momento.") from exc
    billing = build_billing_ids(user)
    account_id = str(decoded.get("obfuscatedExternalAccountId") or decoded.get("account_id") or "")
    if account_id.lower() != billing["obfuscated_account_id"].lower():
        raise validation_error(
            "A compra não pertence ao usuário autenticado.",
            {"obfuscated_account_id": ["obfuscatedExternalAccountId não corresponde ao usuário."]},
        )
    product_id = str(decoded.get("productId") or payload.get("product_id") or "")
    base_plan_id = str(decoded.get("basePlanId") or payload.get("base_plan_id") or "")
    if not product_id:
        raise validation_error("Compra sem productId.", {"product_id": ["Obrigatório."]})
    store_product = _find_plan_for_store_product(StoreProduct.PROVIDER_GOOGLE_PLAY, product_id, base_plan_id)
    expires_at = _to_datetime(decoded.get("expiryTime") or decoded.get("expires_at") or decoded.get("expiry_time"))
    status = _map_google_state(decoded.get("subscriptionState") or decoded.get("state"))
    if status == Subscription.STATUS_ACTIVE and expires_at is not None and expires_at <= dj_timezone.now():
        status = Subscription.STATUS_EXPIRED
    environment = str(decoded.get("environment") or "production").lower()
    subscription = _upsert_subscription(
        user,
        provider=StoreProduct.PROVIDER_GOOGLE_PLAY,
        product_id=product_id,
        base_plan_id=store_product.base_plan_id or base_plan_id,
        plan=store_product.plan,
        purchase_token=purchase_token,
        original_transaction_id="",
        status=status,
        expires_at=expires_at,
        auto_renew=bool(decoded.get("autoRenew", True)),
        environment=environment,
        latest_event_at=dj_timezone.now(),
        raw=decoded,
    )
    ack_state = str(decoded.get("acknowledgementState") or decoded.get("ack_state") or "")
    if ack_state.upper() in {"ACKNOWLEDGEMENT_STATE_PENDING", "PENDING"}:
        try:
            google_verifier.acknowledge_purchase(purchase_token)
        except Exception:
            pass
    return subscription


def verify_purchase(user, provider: str, payload: dict) -> dict:
    provider = str(provider or "").strip().lower()
    if provider in {"app_store", "apple", "ios"}:
        provider = StoreProduct.PROVIDER_APP_STORE
    elif provider in {"google_play", "google", "android"}:
        provider = StoreProduct.PROVIDER_GOOGLE_PLAY
    else:
        raise validation_error("Provedor inválido.", {"provider": ["Use app_store ou google_play."]})
    with transaction.atomic():
        if provider == StoreProduct.PROVIDER_APP_STORE:
            subscription = _verify_apple(user, payload)
        else:
            subscription = _verify_google(user, payload)
        emit_event(
            "subscription.changed",
            {"subscription_id": str(subscription.id), "user_id": str(user.id), "status": subscription.status},
            aggregate_type="subscription",
            aggregate_id=str(subscription.id),
        )
    result = get_entitlements_payload(user)
    result["subscription"] = serialize_subscription(subscription)
    return result


def restore_purchases(user, provider: str, payload: dict) -> dict:
    provider = str(provider or "").strip().lower()
    restored = 0
    errors = []
    with transaction.atomic():
        if provider in {"app_store", "apple", "ios"}:
            items = payload.get("transactions") or payload.get("signed_transactions") or []
            if isinstance(payload.get("signed_transaction"), str):
                items = list(items) + [payload["signed_transaction"]]
            for index, signed in enumerate(items):
                try:
                    _verify_apple(user, {"signed_transaction": signed})
                    restored += 1
                except DomainError as exc:
                    errors.append({"index": index, "detail": str(exc.detail)})
        elif provider in {"google_play", "google", "android"}:
            tokens = payload.get("purchase_tokens") or []
            if isinstance(payload.get("purchase_token"), str):
                tokens = list(tokens) + [payload["purchase_token"]]
            for index, token in enumerate(tokens):
                try:
                    _verify_google(user, {"purchase_token": token})
                    restored += 1
                except DomainError as exc:
                    errors.append({"index": index, "detail": str(exc.detail)})
        else:
            raise validation_error("Provedor inválido.", {"provider": ["Use app_store ou google_play."]})
    result = get_entitlements_payload(user)
    result["restored"] = restored
    result["errors"] = errors
    return result


def plans_payload() -> list[dict]:
    plans = Plan.objects.filter(is_active=True).prefetch_related("store_products")
    return [
        {
            "code": plan.code,
            "name": plan.name,
            "description": plan.description,
            "price": float(plan.price),
            "currency": plan.currency,
            "period": plan.period,
            "entitlements": plan.entitlements,
            "family_seats": plan.family_seats,
            "store_products": [
                {"provider": sp.provider, "product_id": sp.product_id, "base_plan_id": sp.base_plan_id}
                for sp in plan.store_products.all()
                if sp.is_active
            ],
        }
        for plan in plans
    ]


def _extract_apple_notification(decoded: dict) -> dict:
    event_id = decoded.get("notificationUUID") or decoded.get("notificationId") or ""
    ntype = str(decoded.get("notificationType") or decoded.get("type") or "").upper()
    original_id = decoded.get("originalTransactionId") or ""
    expires_at = _to_datetime(decoded.get("expiresDate"))
    transaction = {}
    data = decoded.get("data")
    if isinstance(data, dict):
        signed = data.get("signedTransactionInfo")
        if isinstance(signed, str) and signed.startswith("fake-apple:"):
            try:
                transaction = json.loads(signed[len("fake-apple:") :])
            except ValueError:
                transaction = {}
        for key in ("bundleId",):
            if key in data:
                decoded.setdefault(key, data[key])
    if not original_id:
        original_id = transaction.get("originalTransactionId") or transaction.get("original_transaction_id") or ""
    if expires_at is None:
        expires_at = _to_datetime(transaction.get("expiresDate"))
    return {
        "event_id": str(event_id),
        "type": ntype,
        "original_transaction_id": str(original_id),
        "expires_at": expires_at,
        "transaction": transaction,
    }


def process_apple_webhook(payload: dict) -> dict:
    signed_payload = payload.get("signedPayload") if isinstance(payload, dict) else None
    if not isinstance(signed_payload, str) or not signed_payload:
        raise validation_error("`signedPayload` obrigatório.", {"signedPayload": ["Este campo é obrigatório."]})
    try:
        decoded = verify_signed_payload(signed_payload)
    except StoreInvalidPurchase as exc:
        raise validation_error("Notificação da App Store inválida.", {"signedPayload": [str(exc)]}) from exc
    except StoreUnavailable as exc:
        raise service_unavailable("App Store indisponível no momento.") from exc
    extracted = _extract_apple_notification(decoded if isinstance(decoded, dict) else {})
    event_id = extracted["event_id"] or f"payload:{hash(json.dumps(decoded, default=str, sort_keys=True))}"
    event, created = PurchaseEvent.objects.get_or_create(
        provider=StoreProduct.PROVIDER_APP_STORE,
        event_id=event_id,
        defaults={"type": extracted["type"], "payload": decoded if isinstance(decoded, dict) else {}},
    )
    if not created and event.status == PurchaseEvent.STATUS_PROCESSED:
        return {"processed": False, "duplicate": True}
    with transaction.atomic():
        subscription = None
        if extracted["original_transaction_id"]:
            subscription = Subscription.objects.filter(
                provider=StoreProduct.PROVIDER_APP_STORE,
                original_transaction_id=extracted["original_transaction_id"],
            ).first()
        if subscription is not None:
            ntype = extracted["type"]
            if ntype in APPLE_REVOKED_TYPES:
                subscription.status = Subscription.STATUS_REVOKED
            elif ntype in APPLE_EXPIRED_TYPES:
                subscription.status = Subscription.STATUS_EXPIRED
            elif ntype == "DID_FAIL_TO_RENEW":
                now = dj_timezone.now()
                if subscription.expires_at and subscription.expires_at > now:
                    subscription.status = Subscription.STATUS_GRACE
                elif extracted["expires_at"] and extracted["expires_at"] > now:
                    subscription.status = Subscription.STATUS_GRACE
                else:
                    subscription.status = Subscription.STATUS_EXPIRED
            elif ntype in APPLE_ACTIVE_TYPES or ntype == "DID_CHANGE_RENEWAL_STATUS":
                if extracted["expires_at"] is not None:
                    subscription.expires_at = extracted["expires_at"]
                if subscription.status not in APPLE_REVOKED_TYPES or ntype in APPLE_ACTIVE_TYPES:
                    subscription.status = (
                        Subscription.STATUS_ACTIVE
                        if subscription.expires_at is None or subscription.expires_at > dj_timezone.now()
                        else Subscription.STATUS_EXPIRED
                    )
            if extracted["expires_at"] is not None:
                subscription.expires_at = extracted["expires_at"]
            subscription.latest_event_at = dj_timezone.now()
            subscription.raw = decoded if isinstance(decoded, dict) else {}
            subscription.save()
            emit_event(
                "subscription.changed",
                {"subscription_id": str(subscription.id), "user_id": str(subscription.user_id), "status": subscription.status},
                aggregate_type="subscription",
                aggregate_id=str(subscription.id),
            )
        event.status = PurchaseEvent.STATUS_PROCESSED
        event.processed_at = dj_timezone.now()
        event.type = extracted["type"]
        event.save(update_fields=["status", "processed_at", "type", "updated_at"])
    return {"processed": True, "duplicate": False}


def process_google_webhook(payload: dict, authorization: str = "") -> dict:
    if not isinstance(authorization, str) or not authorization.lower().startswith("bearer "):
        raise DomainError("Token OIDC ausente.", code="UNAUTHENTICATED", status_code=401)
    token = authorization.split(" ", 1)[1].strip()
    try:
        google_verifier.verify_pubsub_token(token)
    except GooglePlayInvalidPurchase as exc:
        raise DomainError("Token OIDC inválido.", code="UNAUTHENTICATED", status_code=401) from exc
    except GooglePlayUnavailable as exc:
        raise service_unavailable("Validação do Pub/Sub indisponível.") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("message"), dict):
        raise validation_error("Envelope Pub/Sub inválido.", {"message": ["Obrigatório."]})
    message = payload["message"]
    message_id = str(message.get("messageId") or "")
    if not message_id:
        raise validation_error("`messageId` obrigatório.", {"messageId": ["Obrigatório."]})
    event, created = PurchaseEvent.objects.get_or_create(
        provider=StoreProduct.PROVIDER_GOOGLE_PLAY,
        event_id=message_id,
        defaults={"payload": payload},
    )
    if not created and event.status == PurchaseEvent.STATUS_PROCESSED:
        return {"processed": False, "duplicate": True}
    raw_data = message.get("data") or ""
    try:
        decoded = json.loads(base64.b64decode(raw_data).decode("utf-8"))
    except Exception as exc:
        raise validation_error("Payload RTDN inválido.", {"message": ["Base64/JSON inválido."]}) from exc
    package_name = str(decoded.get("packageName") or "")
    if settings.GOOGLE_PLAY_PACKAGE_NAME and package_name and package_name != settings.GOOGLE_PLAY_PACKAGE_NAME:
        raise validation_error("packageName inesperado.", {"packageName": ["Pacote desconhecido."]})
    notification = decoded.get("subscriptionNotification") if isinstance(decoded.get("subscriptionNotification"), dict) else {}
    purchase_token = str(notification.get("purchaseToken") or decoded.get("purchaseToken") or "")
    notification_type = notification.get("notificationType")
    event.type = str(notification_type or "")
    with transaction.atomic():
        subscription = None
        if purchase_token:
            subscription = Subscription.objects.filter(
                provider=StoreProduct.PROVIDER_GOOGLE_PLAY, purchase_token=purchase_token
            ).first()
        if subscription is not None and purchase_token:
            try:
                current = google_verifier.verify_purchase(purchase_token)
                new_status = _map_google_state(current.get("subscriptionState"))
                expires_at = _to_datetime(current.get("expiryTime"))
                if new_status == Subscription.STATUS_ACTIVE and expires_at is not None and expires_at <= dj_timezone.now():
                    new_status = Subscription.STATUS_EXPIRED
                subscription.status = new_status
                if expires_at is not None:
                    subscription.expires_at = expires_at
                subscription.raw = current
                subscription.latest_event_at = dj_timezone.now()
                ack_state = str(current.get("acknowledgementState") or "")
                if ack_state.upper() in {"ACKNOWLEDGEMENT_STATE_PENDING", "PENDING"}:
                    try:
                        google_verifier.acknowledge_purchase(purchase_token)
                    except Exception:
                        pass
                subscription.save()
                emit_event(
                    "subscription.changed",
                    {"subscription_id": str(subscription.id), "user_id": str(subscription.user_id), "status": subscription.status},
                    aggregate_type="subscription",
                    aggregate_id=str(subscription.id),
                )
            except Exception as exc:
                event.error = str(exc)[:2000]
                event.save(update_fields=["error", "updated_at"])
                raise service_unavailable("Não foi possível confirmar a assinatura no Google Play.") from exc
        event.status = PurchaseEvent.STATUS_PROCESSED
        event.processed_at = dj_timezone.now()
        event.save(update_fields=["status", "processed_at", "type", "updated_at"])
    return {"processed": True, "duplicate": False}
