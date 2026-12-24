import base64
import gzip
import json
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from library.models import ScanHistoryItem
from offline.models import OfflinePack
from offline.services import build_pack_release
from subscriptions.models import Plan, StoreProduct, Subscription
from tests.helpers import (
    client_for,
    fake_apple_transaction,
    fake_google_token,
    give_premium,
    make_product,
)


def setup_plan(code="app.kume.premium", *, google_plan="kume.premium", base_plan="monthly", entitlements=None, seats=5):
    plan = Plan.objects.create(
        code=f"plan-{uuid.uuid4().hex[:6]}",
        name="Kume Premium",
        price="19.90",
        currency="BRL",
        period="monthly",
        entitlements=entitlements or ["family", "insights", "offline", "advanced_filters"],
        family_seats=seats,
    )
    StoreProduct.objects.create(plan=plan, provider="app_store", product_id=code)
    StoreProduct.objects.create(plan=plan, provider="google_play", product_id=google_plan, base_plan_id=base_plan)
    return plan


def apple_signed(user, **kwargs):
    return "fake-apple:" + json.dumps(fake_apple_transaction(user, **kwargs))


# ---------------------------------------------------------------------------
# Plans / verify / restore / entitlements
# ---------------------------------------------------------------------------


def test_plans_public(api):
    setup_plan()
    response = api.get("/premium/plans/")
    assert response.status_code == 200
    plans = response.json()["plans"]
    assert len(plans) == 1
    assert plans[0]["price"] == 19.9
    assert plans[0]["family_seats"] == 5
    assert {sp["provider"] for sp in plans[0]["store_products"]} == {"app_store", "google_play"}


def test_verify_apple_subscription(user, auth_client):
    setup_plan()
    transaction = fake_apple_transaction(user, "app.kume.premium")
    response = auth_client.post(
        "/premium/verify/",
        {"provider": "app_store", "signed_transaction": "fake-apple:" + json.dumps(transaction)},
        format="json",
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["is_premium"] is True
    assert body["plan"]["name"] == "Kume Premium"
    assert body["entitlements"] == {"family": True, "insights": True, "offline": True, "advanced_filters": True}
    assert body["subscription"]["status"] == "active"
    assert body["subscription"]["provider"] == "app_store"

    entitlements = auth_client.get("/premium/entitlements/")
    assert entitlements.status_code == 200
    assert entitlements.json()["is_premium"] is True

    login = auth_client.get("/users/login/").json()
    assert login["plan"]["is_premium"] is True
    assert login["plan"]["plan"]["name"] == "Kume Premium"

    # Verify again with the same originalTransactionId -> idempotent upsert
    response = auth_client.post(
        "/premium/verify/",
        {"provider": "app_store", "signed_transaction": "fake-apple:" + json.dumps(transaction)},
        format="json",
    )
    assert response.status_code == 200
    assert Subscription.objects.filter(user=user).count() == 1


def test_verify_apple_rejects_wrong_user_and_bad_payloads(user, auth_client, make_user):
    setup_plan()
    other = make_user(name="Outra")
    transaction = fake_apple_transaction(other, "app.kume.premium")
    response = auth_client.post(
        "/premium/verify/",
        {"provider": "app_store", "signed_transaction": "fake-apple:" + json.dumps(transaction)},
        format="json",
    )
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_ERROR"

    bad_token = auth_client.post(
        "/premium/verify/", {"provider": "app_store", "signed_transaction": "not-signed"}, format="json"
    )
    assert bad_token.status_code == 400

    missing = auth_client.post("/premium/verify/", {"provider": "app_store"}, format="json")
    assert missing.status_code == 400

    unknown_product = "fake-apple:" + json.dumps(fake_apple_transaction(user, "app.kume.unknown"))
    response = auth_client.post(
        "/premium/verify/", {"provider": "app_store", "signed_transaction": unknown_product}, format="json"
    )
    assert response.status_code == 400
    assert "product_id" in response.json()["errors"]

    bad_provider = auth_client.post("/premium/verify/", {"provider": "paypal"}, format="json")
    assert bad_provider.status_code == 400


def test_verify_google_subscription_and_states(user, auth_client):
    setup_plan()
    token = fake_google_token(user, "kume.premium", base_plan_id="monthly")
    response = auth_client.post("/premium/verify/", {"provider": "google_play", "purchase_token": token}, format="json")
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["is_premium"] is True
    assert body["subscription"]["provider"] == "google_play"
    assert body["subscription"]["status"] == "active"

    subscription = Subscription.objects.get(user=user, provider="google_play")
    assert subscription.base_plan_id == "monthly"
    assert subscription.plan is not None

    # ON_HOLD state revokes the entitlement (mapping is also unit-tested below)
    subscription.status = "on_hold"
    subscription.expires_at = timezone.now() + timedelta(days=2)
    subscription.save()
    assert auth_client.get("/premium/entitlements/").json()["is_premium"] is False
    assert auth_client.get("/premium/entitlements/").json()["entitlements"]["family"] is False


def test_google_state_mapping():
    from subscriptions.services import _map_google_state

    assert _map_google_state("SUBSCRIPTION_STATE_ACTIVE") == "active"
    assert _map_google_state("SUBSCRIPTION_STATE_IN_GRACE_PERIOD") == "grace"
    assert _map_google_state("SUBSCRIPTION_STATE_ON_HOLD") == "on_hold"
    assert _map_google_state("SUBSCRIPTION_STATE_PAUSED") == "paused"
    assert _map_google_state("SUBSCRIPTION_STATE_EXPIRED") == "expired"
    assert _map_google_state("SUBSCRIPTION_STATE_PENDING") == "pending"
    assert _map_google_state("SUBSCRIPTION_STATE_CANCELED") == "active"
    assert _map_google_state("unknown") == "pending"


def test_verify_google_rejects_wrong_account_and_bad_token(user, auth_client):
    setup_plan()
    token = fake_google_token(user, "kume.premium", account_id="someone-else")
    response = auth_client.post("/premium/verify/", {"provider": "google_play", "purchase_token": token}, format="json")
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_ERROR"

    response = auth_client.post("/premium/verify/", {"provider": "google_play", "purchase_token": "garbage"}, format="json")
    assert response.status_code == 400


def test_restore_apple_purchases(user, auth_client, make_user):
    setup_plan()
    good = apple_signed(user)
    other = make_user(name="Outra")
    foreign = apple_signed(other)
    response = auth_client.post(
        "/premium/restore/",
        {"provider": "app_store", "transactions": [good, foreign]},
        format="json",
    )
    assert response.status_code == 200
    body = response.json()
    assert body["restored"] == 1
    assert len(body["errors"]) == 1
    assert body["is_premium"] is True

    bad_provider = auth_client.post("/premium/restore/", {"provider": "x"}, format="json")
    assert bad_provider.status_code == 400


def test_restore_google_purchases(user, auth_client):
    setup_plan()
    token = fake_google_token(user, "kume.premium")
    response = auth_client.post("/premium/restore/", {"provider": "google_play", "purchase_tokens": [token]}, format="json")
    assert response.status_code == 200
    assert response.json()["restored"] == 1
    assert response.json()["is_premium"] is True


@pytest.mark.parametrize("state,expected_premium", [("grace", True), ("billing_retry", True), ("on_hold", False), ("paused", False), ("expired", False)])
def test_active_subscription_statuses(user, auth_client, state, expected_premium):
    plan = setup_plan()
    subscription = Subscription.objects.create(
        user=user,
        provider="app_store",
        product_id="app.kume.premium",
        plan=plan,
        status=state,
        expires_at=timezone.now() + timedelta(days=5),
        original_transaction_id=f"orig-{state}",
    )
    assert auth_client.get("/premium/entitlements/").json()["is_premium"] is expected_premium
    subscription.expires_at = timezone.now() - timedelta(days=1)
    subscription.status = "active"
    subscription.save()
    assert auth_client.get("/premium/entitlements/").json()["is_premium"] is False


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------


def test_apple_webhook_expires_and_dedupes(api, user, auth_client):
    setup_plan()
    transaction = fake_apple_transaction(user, "app.kume.premium")
    auth_client.post(
        "/premium/verify/",
        {"provider": "app_store", "signed_transaction": "fake-apple:" + json.dumps(transaction)},
        format="json",
    )
    notification = {
        "notificationUUID": "notif-expire-1",
        "notificationType": "EXPIRED",
        "originalTransactionId": transaction["originalTransactionId"],
    }
    signed = "fake-apple:" + json.dumps(notification)
    response = api.post("/premium/webhooks/app-store/", {"signedPayload": signed}, format="json")
    assert response.status_code == 200
    assert response.json()["processed"] is True
    assert auth_client.get("/premium/entitlements/").json()["is_premium"] is False

    replay = api.post("/premium/webhooks/app-store/", {"signedPayload": signed}, format="json")
    assert replay.status_code == 200
    assert replay.json()["duplicate"] is True

    renew = {
        "notificationUUID": "notif-renew-1",
        "notificationType": "DID_RENEW",
        "originalTransactionId": transaction["originalTransactionId"],
        "expiresDate": int((timezone.now() + timedelta(days=30)).timestamp() * 1000),
    }
    response = api.post("/premium/webhooks/app-store/", {"signedPayload": "fake-apple:" + json.dumps(renew)}, format="json")
    assert response.status_code == 200
    assert auth_client.get("/premium/entitlements/").json()["is_premium"] is True

    invalid = api.post("/premium/webhooks/app-store/", {"signedPayload": "nope"}, format="json")
    assert invalid.status_code == 400


def test_apple_webhook_failed_renew_grace(api, user, auth_client):
    setup_plan()
    transaction = fake_apple_transaction(user, "app.kume.premium")
    auth_client.post(
        "/premium/verify/",
        {"provider": "app_store", "signed_transaction": "fake-apple:" + json.dumps(transaction)},
        format="json",
    )
    notification = {
        "notificationUUID": "notif-fail-1",
        "notificationType": "DID_FAIL_TO_RENEW",
        "originalTransactionId": transaction["originalTransactionId"],
        "expiresDate": int((timezone.now() + timedelta(days=2)).timestamp() * 1000),
    }
    response = api.post("/premium/webhooks/app-store/", {"signedPayload": "fake-apple:" + json.dumps(notification)}, format="json")
    assert response.status_code == 200
    subscription = Subscription.objects.get(original_transaction_id=transaction["originalTransactionId"])
    assert subscription.status == "grace"
    assert auth_client.get("/premium/entitlements/").json()["is_premium"] is True


def test_google_webhook_auth_dedupe_and_invalid(api, user, auth_client):
    setup_plan()
    token = fake_google_token(user, "kume.premium")
    auth_client.post("/premium/verify/", {"provider": "google_play", "purchase_token": token}, format="json")

    rtdn = {
        "version": "1.0",
        "packageName": "app.kume",
        "eventTimeMillis": "1700000000000",
        "subscriptionNotification": {"version": "1.0", "notificationType": 3, "purchaseToken": token},
    }
    envelope = {
        "message": {
            "messageId": "msg-1",
            "data": base64.b64encode(json.dumps(rtdn).encode()).decode(),
        }
    }
    no_auth = api.post("/premium/webhooks/google-play/", envelope, format="json")
    assert no_auth.status_code == 401
    assert no_auth.json()["code"] == "UNAUTHENTICATED"

    response = api.post("/premium/webhooks/google-play/", envelope, format="json", HTTP_AUTHORIZATION="Bearer fake-oidc-token")
    assert response.status_code == 204
    replay = api.post("/premium/webhooks/google-play/", envelope, format="json", HTTP_AUTHORIZATION="Bearer fake-oidc-token")
    assert replay.status_code == 200
    assert replay.json()["duplicate"] is True

    bad = api.post("/premium/webhooks/google-play/", {"message": {"messageId": "msg-2", "data": "not-base64"}}, format="json", HTTP_AUTHORIZATION="Bearer fake")
    assert bad.status_code == 400


# ---------------------------------------------------------------------------
# Family
# ---------------------------------------------------------------------------


def test_family_requires_premium(auth_client, user):
    response = auth_client.get("/premium/family/")
    assert response.status_code == 403
    assert response.json()["code"] == "PREMIUM_REQUIRED"
    post = auth_client.post("/premium/family/", {"name": "João"}, format="json")
    assert post.status_code == 403


def test_family_crud_and_seat_limit(user, auth_client):
    give_premium(user, entitlements=("family",), seats=2)
    listing = auth_client.get("/premium/family/")
    assert listing.status_code == 200
    assert listing.json() == {"members": [], "seats": 2}

    created = auth_client.post(
        "/premium/family/",
        {"name": "João", "goal": "muscle_gain", "allergies": ["milk"], "avoid_additives": ["e621"]},
        format="json",
    )
    assert created.status_code == 201
    member = created.json()
    assert member["name"] == "João"
    assert member["allergies"] == ["milk"]
    assert member["avoid_additives"] == ["INS 621"]

    second = auth_client.post("/premium/family/", {"name": "Maria"}, format="json")
    assert second.status_code == 201
    third = auth_client.post("/premium/family/", {"name": "Pedro"}, format="json")
    assert third.status_code == 400
    assert third.json()["code"] == "FAMILY_LIMIT_REACHED"
    assert auth_client.post("/premium/family/", {"goal": "x"}, format="json").status_code == 400

    patched = auth_client.patch(f"/premium/family/{member['id']}/", {"name": "João Pedro", "goal": "weight_loss"}, format="json")
    assert patched.status_code == 200
    assert patched.json()["name"] == "João Pedro"
    assert patched.json()["goal"] == "weight_loss"
    assert patched.json()["allergies"] == ["milk"]

    product = make_product(name="Leite em Pó", allergens=["milk"])
    family_eval = auth_client.get(f"/products/{product.id}/family/")
    assert family_eval.status_code == 200
    results = family_eval.json()["members"]
    assert len(results) == 2
    joao = next(item for item in results if item["member"]["name"] == "João Pedro")
    assert joao["safety"]["status"] == "alert"
    assert joao["for_you"]["label"] == "avoid"
    maria = next(item for item in results if item["member"]["name"] == "Maria")
    assert maria["safety"]["status"] == "ok"

    deleted = auth_client.delete(f"/premium/family/{member['id']}/")
    assert deleted.status_code == 204
    missing = auth_client.delete(f"/premium/family/{member['id']}/")
    assert missing.status_code == 404


def test_family_scoped_to_owner(user, make_user, client_factory):
    give_premium(user, entitlements=("family",))
    created = client_for(user).post("/premium/family/", {"name": "João"}, format="json").json()
    other = make_user(name="Outra")
    assert client_for(other).delete(f"/premium/family/{created['id']}/").status_code == 403
    give_premium(other, entitlements=("family",))
    assert client_for(other).delete(f"/premium/family/{created['id']}/").status_code == 404


# ---------------------------------------------------------------------------
# Insights
# ---------------------------------------------------------------------------


def test_insights_requires_premium(auth_client):
    assert auth_client.get("/premium/insights/").status_code == 403


def test_insights_aggregation(user, auth_client):
    give_premium(user, entitlements=("insights",))
    good = make_product(name="Bom", grade="a", allergens=[])
    bad = make_product(name="Ruim", grade="e", allergens=["milk"])
    auth_client.put("/users/profile/", {"goal": "healthy_eating", "allergies": ["milk"], "restrictions": [], "avoid_additives": []}, format="json")
    now = timezone.now()
    ScanHistoryItem.objects.create(user=user, product=good, barcode=good.barcode, scanned_at=now - timedelta(days=1))
    ScanHistoryItem.objects.create(user=user, product=bad, barcode=bad.barcode, scanned_at=now - timedelta(days=2))
    ScanHistoryItem.objects.create(user=user, barcode="7890000000000", product=None, scanned_at=now - timedelta(days=3))
    ScanHistoryItem.objects.create(user=user, product=good, barcode=good.barcode, scanned_at=now - timedelta(days=20))

    week = auth_client.get("/premium/insights/?period=week")
    assert week.status_code == 200
    body = week.json()
    assert body["period"] == "week"
    assert body["scans_count"] == 3
    assert body["scored_scans"] == 2
    assert body["average_quality"] == 51.0
    assert body["best_product"]["name"] == "Bom"
    assert body["worst_product"]["name"] == "Ruim"
    assert body["alerts_count"] == 1

    month = auth_client.get("/premium/insights/?period=month").json()
    assert month["scans_count"] == 4

    bad_period = auth_client.get("/premium/insights/?period=year")
    assert bad_period.status_code == 400


# ---------------------------------------------------------------------------
# Offline packs
# ---------------------------------------------------------------------------


def test_offline_manifest_requires_premium(auth_client):
    assert auth_client.get("/premium/offline/manifest/").status_code == 403


def test_offline_manifest_and_download_full_and_delta(user, auth_client):
    give_premium(user, entitlements=("offline",))
    pack = OfflinePack.objects.create(slug="catalog", name="Catálogo Kume", description="Pacote base")
    empty_manifest = auth_client.get("/premium/offline/manifest/").json()
    assert empty_manifest["packs"][0]["latest_version"] is None

    product1 = make_product(name="Arroz", grade="a")
    version1 = build_pack_release(pack)
    assert version1.version == 1
    assert version1.product_count == 1

    manifest = auth_client.get("/premium/offline/manifest/").json()
    entry = manifest["packs"][0]
    assert entry["latest_version"] == 1
    assert entry["product_count"] == 1
    assert entry["size_bytes"] > 0

    full = auth_client.get(f"/premium/offline/packs/{pack.id}/")
    assert full.status_code == 200
    assert full["Content-Type"] == "application/gzip"
    assert full["X-Kume-Pack-Version"] == "1"
    assert full["X-Kume-Pack-Full"] == "true"
    lines = gzip.decompress(full.content).decode().splitlines()
    meta = json.loads(lines[0])
    assert meta["full"] is True
    assert meta["to_version"] == 1
    product_lines = [json.loads(line) for line in lines[1:]]
    assert product_lines[0]["type"] == "product"
    assert product_lines[0]["data"]["id"] == str(product1.id)
    assert "for_you" not in product_lines[0]["data"]

    product2 = make_product(name="Feijão", grade="b")
    version2 = build_pack_release(pack)
    assert version2.version == 2

    delta = auth_client.get(f"/premium/offline/packs/{pack.id}/?since=1")
    assert delta.status_code == 200
    assert delta["X-Kume-Pack-Version"] == "2"
    assert delta["X-Kume-Pack-Full"] == "false"
    delta_lines = gzip.decompress(delta.content).decode().splitlines()
    delta_meta = json.loads(delta_lines[0])
    assert delta_meta["from_version"] == 1
    assert delta_meta["to_version"] == 2
    delta_products = [json.loads(line) for line in delta_lines[1:]]
    assert [item["data"]["id"] for item in delta_products] == [str(product2.id)]

    empty_delta = auth_client.get(f"/premium/offline/packs/{pack.id}/?since=2")
    assert empty_delta.status_code == 200
    assert len(gzip.decompress(empty_delta.content).decode().splitlines()) == 1

    bad_since = auth_client.get(f"/premium/offline/packs/{pack.id}/?since=abc")
    assert bad_since.status_code == 400

    missing = auth_client.get(f"/premium/offline/packs/{uuid.uuid4()}/")
    assert missing.status_code == 404


def test_offline_pack_without_versions_download_404(user, auth_client):
    give_premium(user, entitlements=("offline",))
    pack = OfflinePack.objects.create(slug="empty", name="Vazio")
    response = auth_client.get(f"/premium/offline/packs/{pack.id}/")
    assert response.status_code == 404
