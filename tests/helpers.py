from __future__ import annotations

import base64
import json
import uuid
from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from accounts.services import generate_handle, get_or_create_profile, get_or_create_settings
from catalog.models import ProductCategory
from catalog.services import ingest_mapped_product
from ledger.services import award_points
from subscriptions.models import Plan, Subscription


def make_token(uid: str, *, email: str | None = None, name: str | None = None, provider: str = "password") -> str:
    claims = {"uid": uid, "sub": uid, "firebase": {"sign_in_provider": provider}}
    if email:
        claims["email"] = email
    if name:
        claims["name"] = name
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"fake:{uid}:{payload}"


def client_for(user=None, *, token: str | None = None) -> APIClient:
    client = APIClient()
    if user is not None:
        token = make_token(user.firebase_uid, email=user.email, name=user.name)
    if token:
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def create_user(
    *,
    uid: str | None = None,
    email: str | None = None,
    name: str = "Ana",
    is_staff: bool = False,
    points: int = 0,
    handle: str | None = None,
    review_suspended: bool = False,
) -> User:
    uid = uid or f"uid-{uuid.uuid4().hex[:10]}"
    user = User.objects.create_user(
        firebase_uid=uid,
        email=email or f"{uid}@example.com",
        name=name,
        is_staff=is_staff,
        review_suspended=review_suspended,
    )
    user.handle = handle or generate_handle(name)
    user.save(update_fields=["handle", "updated_at"])
    get_or_create_profile(user)
    get_or_create_settings(user)
    if points:
        award_points(
            user,
            points,
            source="adjustment",
            idempotency_key=f"seed-points:{user.id}:{points}",
            description="Pontos de teste",
        )
    return user


def make_product(
    *,
    name: str = "Club Social Integral",
    brand: str = "Club Social",
    barcode: str | None = None,
    grade: str | None = "c",
    nova: int | None = 3,
    additives: list[str] | None = None,
    allergens: list[str] | None = None,
    traces: list[str] | None = None,
    nutrition: dict | None = None,
    attributes: dict | None = None,
    ingredients: list | None = None,
    ingredients_text: str = "Farinha de trigo, açúcar, sal",
    categories: list | None = None,
    category_tags: list[str] | None = None,
    source_name: str = "Open Food Facts",
    image_urls: list[str] | None = None,
    quantity: str = "144 g",
):
    if barcode is None:
        barcode = "789" + f"{uuid.uuid4().int % 10**10:010d}"
    attrs = dict(attributes or {})
    if grade is not None and "nutriscore_grade" not in attrs:
        attrs["nutriscore_grade"] = grade
    if nova is not None and "nova_group" not in attrs:
        attrs["nova_group"] = nova
    canonical = {
        "barcode": barcode,
        "name": name,
        "brand": brand,
        "quantity": quantity,
        "categories_tags": list(category_tags or []),
        "ingredients_text": ingredients_text,
        "ingredients": ingredients or [{"position": 1, "text": "Farinha de trigo", "is_additive": False}],
        "additives": list(additives or []),
        "allergens": list(allergens or []),
        "traces": list(traces or []),
        "nutrition": dict(nutrition or {}),
        "attributes": attrs,
        "image_urls": list(image_urls or []),
        "source_updated_at": timezone.now(),
    }
    product = ingest_mapped_product(canonical, source_name=source_name, raw_source={"test": True})
    for category in categories or []:
        ProductCategory.objects.get_or_create(product=product, category=category)
    return product


def give_premium(user, entitlements=("family", "insights", "offline", "advanced_filters"), *, seats: int = 5):
    key = "-".join(sorted(entitlements)) or "none"
    plan, _ = Plan.objects.get_or_create(
        code=f"test-{key}"[:50],
        defaults={"name": f"Plano {key}", "price": 19.9, "currency": "BRL", "period": "monthly", "entitlements": list(entitlements), "family_seats": seats},
    )
    plan.entitlements = list(entitlements)
    plan.family_seats = seats
    plan.save()
    return Subscription.objects.create(
        user=user,
        provider="app_store",
        product_id="test.premium",
        plan=plan,
        status="active",
        expires_at=timezone.now() + timedelta(days=30),
        original_transaction_id=f"orig-{uuid.uuid4().hex}",
    )


def fake_apple_transaction(user, plan_product_id="app.kume.premium", *, original_id=None, expires_in_days=30, app_account_token=None):
    from accounts.services import build_billing_ids

    token = app_account_token or build_billing_ids(user)["app_account_token"]
    return {
        "transactionId": f"tx-{uuid.uuid4().hex[:8]}",
        "originalTransactionId": original_id or f"orig-{uuid.uuid4().hex[:8]}",
        "productId": plan_product_id,
        "appAccountToken": token,
        "expiresDate": int((timezone.now() + timedelta(days=expires_in_days)).timestamp() * 1000),
        "environment": "sandbox",
    }


def fake_google_token(user, product_id="kume.premium", *, base_plan_id="monthly", state="SUBSCRIPTION_STATE_ACTIVE", expires_in_days=30, account_id=None):
    from accounts.services import build_billing_ids

    token = account_id or build_billing_ids(user)["obfuscated_account_id"]
    payload = {
        "purchaseToken": f"google-{uuid.uuid4().hex}",
        "productId": product_id,
        "basePlanId": base_plan_id,
        "obfuscatedExternalAccountId": token,
        "subscriptionState": state,
        "expiryTime": (timezone.now() + timedelta(days=expires_in_days)).isoformat(),
        "environment": "sandbox",
    }
    return "fake-google:" + json.dumps(payload)
