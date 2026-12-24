import json
import uuid

import pytest
from django.utils import timezone

from accounts.models import User
from accounts.services import build_billing_ids, normalize_profile_payload
from catalog.models import Product
from catalog.services import build_product_payload
from catalog.tasks import fetch_off_product, refresh_stale_products
from contributions.models import Submission
from gamification.models import LeagueWeek
from gamification.tasks import finalize_league_week
from integrations.firebase.auth import (
    FirebaseUnavailable,
    delete_user,
    revoke_refresh_tokens,
)
from integrations.firebase.messaging import send_push
from library.models import Favorite, ScanHistoryItem
from library.services import record_scan, sync_history
from notifications.services import notify_user
from offline.models import OfflinePack
from offline.services import build_pack_release, download_pack
from offline.tasks import build_pack_release_task
from scoring.models import ProductScore
from scoring.tasks import (
    rescore_all_products,
    rescore_product,
    warm_user_scores,
)
from subscriptions import services as subscription_services
from tests.helpers import (
    fake_google_token,
    give_premium,
    make_product,
)

# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------


def test_scoring_tasks():
    product = make_product(grade="e", nova=4)
    original = ProductScore.objects.get(product=product)
    result = rescore_product(str(product.id))
    assert result["rescored"] == 1
    assert ProductScore.objects.get(product=product).quality_score == original.quality_score
    assert rescore_product(str(uuid.uuid4()))["rescored"] == 0

    all_result = rescore_all_products()
    assert all_result["rescored"] >= 1
    assert all_result["version"] == "v1"

    user = User.objects.create_user(firebase_uid="warm-uid", email="warm@example.com", name="Warm")
    Favorite.objects.create(user=user, product=product)
    ScanHistoryItem.objects.create(user=user, product=product, barcode=product.barcode)
    warmed = warm_user_scores(str(user.id))
    assert warmed["warmed"] == 2
    assert warm_user_scores(str(uuid.uuid4()))["warmed"] == 0


def test_league_week_finalization_task():
    from datetime import timedelta

    week = LeagueWeek.objects.create(start_at=timezone.now() - timedelta(days=10), end_at=timezone.now() - timedelta(days=3))
    result = finalize_league_week()
    assert result["closed"] == 1
    week.refresh_from_db()
    assert week.status == LeagueWeek.STATUS_CLOSED


def test_offline_pack_task_and_delete_delta():
    pack = OfflinePack.objects.create(slug="task-pack", name="Task Pack")
    product = make_product(name="Base")
    assert build_pack_release_task(str(uuid.uuid4()))["built"] is False
    built = build_pack_release_task(str(pack.id))
    assert built["built"] is True
    assert built["version"] == 1
    assert built["product_count"] == 1

    # Product removed from catalog -> next release records a delete delta
    product.status = Product.STATUS_HIDDEN
    product.save(update_fields=["status"])
    version2 = build_pack_release(pack)
    assert version2.version == 2
    delta = download_pack(pack, since=1)
    import gzip

    lines = [json.loads(line) for line in gzip.decompress(delta["content"]).decode().splitlines()]
    assert lines[1] == {"type": "delete", "product_id": str(product.id)}


def test_catalog_tasks_when_off_disabled(settings):
    settings.OFF_ENABLED = False
    assert fetch_off_product("7891234567890") == {"fetched": False, "reason": "off_disabled"}
    assert refresh_stale_products() == {"refreshed": 0, "reason": "off_disabled"}


# ---------------------------------------------------------------------------
# Firebase integration (fake + misconfiguration paths)
# ---------------------------------------------------------------------------


def test_firebase_fake_side_effect_helpers():
    delete_user("whatever")
    revoke_refresh_tokens("whatever")


def test_firebase_real_mode_without_credentials_raises(settings, monkeypatch):
    settings.FIREBASE_AUTH_FAKE = False
    settings.FIREBASE_SERVICE_ACCOUNT_JSON = ""
    settings.FIREBASE_SERVICE_ACCOUNT_FILE = ""
    import firebase_admin

    monkeypatch.setattr(firebase_admin, "get_app", lambda: (_ for _ in ()).throw(ValueError("no app")))
    from integrations.firebase.auth import verify_id_token

    with pytest.raises(FirebaseUnavailable):
        verify_id_token("token")


def test_firebase_real_mode_with_invalid_json_raises(settings, monkeypatch):
    settings.FIREBASE_AUTH_FAKE = False
    settings.FIREBASE_SERVICE_ACCOUNT_JSON = "{not-json"
    import firebase_admin

    monkeypatch.setattr(firebase_admin, "get_app", lambda: (_ for _ in ()).throw(ValueError("no app")))
    from integrations.firebase.auth import verify_id_token

    with pytest.raises(FirebaseUnavailable):
        verify_id_token("token")


def test_send_push_fake_mode(settings):
    settings.FIREBASE_AUTH_FAKE = True
    result = send_push("registration-token", "Título", "Corpo", {"a": "b"})
    assert result == {"ok": True, "fake": True, "invalid_token": False}


def test_send_push_unconfigured_returns_fake(settings):
    settings.FIREBASE_AUTH_FAKE = False
    settings.FIREBASE_SERVICE_ACCOUNT_JSON = ""
    settings.FIREBASE_SERVICE_ACCOUNT_FILE = ""
    result = send_push("token", "T", "B")
    assert result["ok"] is True


# ---------------------------------------------------------------------------
# Accounts edge cases
# ---------------------------------------------------------------------------


def test_user_manager_validation():
    with pytest.raises(ValueError):
        User.objects.create_user(firebase_uid="", email="x@example.com")
    with pytest.raises(ValueError):
        User.objects.create_superuser(firebase_uid="staff-1", email="staff@example.com", password=None)
    admin = User.objects.create_superuser(firebase_uid="staff-1", email="staff@example.com", password="secret123")
    assert admin.is_staff is True and admin.is_superuser is True
    assert admin.check_password("secret123")


def test_normalize_profile_payload_rejects_bad_shapes():
    with pytest.raises(Exception):
        normalize_profile_payload("bad")
    with pytest.raises(Exception):
        normalize_profile_payload({"goal": 123})
    with pytest.raises(Exception):
        normalize_profile_payload({"restrictions": "lactose"})
    normalized = normalize_profile_payload({"goal": " Músculo ", "avoid_additives": ["E-621", "e-621", "211"]})
    assert normalized["goal"] == "músculo"
    assert normalized["avoid_additives"] == ["INS 621", "INS 211"]


def test_profile_put_with_list_body_400(auth_client):
    response = auth_client.put("/users/profile/", [], format="json")
    assert response.status_code == 400


def test_profile_photo_validation_and_size_limit(auth_client, settings):
    bad_uri = auth_client.post("/users/profile-photo", {"photo": "data:image/png;base64,!!!"}, format="json")
    assert bad_uri.status_code == 400
    missing_uri = auth_client.post("/users/profile-photo", {"photo": "data:image/png"}, format="json")
    assert missing_uri.status_code == 400
    settings.DEFAULT_PROFILE_PHOTO_MAX_SIZE_MB = 0
    too_big = auth_client.post("/users/profile-photo", {"photo": "data:image/png;base64,aGk="}, format="json")
    assert too_big.status_code == 400


def test_patch_user_rejects_non_string_name(auth_client):
    assert auth_client.patch("/users/", {"name": 123}, format="json").status_code == 400


def test_billing_ids_deterministic(user):
    assert build_billing_ids(user) == build_billing_ids(user)


# ---------------------------------------------------------------------------
# Library / catalog edge cases
# ---------------------------------------------------------------------------


def test_sync_history_validates_envelope_and_item_errors(user):
    with pytest.raises(Exception):
        sync_history(user, "not-a-list")
    result = sync_history(
        user,
        [
            "not-a-dict",
            {"barcode": "7891234567890", "scanned_at": "not-a-date"},
            {"barcode": "7891234567890", "source": 123},
        ],
    )
    assert result["accepted"] == 0
    assert len(result["errors"]) == 3


def test_record_scan_validation_errors(user):
    with pytest.raises(Exception):
        record_scan(user, "123")
    with pytest.raises(Exception):
        record_scan(user, "7891234567890", client_scan_id="not-a-uuid")


def test_record_scan_relinks_product_on_duplicate(user):
    product = make_product(barcode="7891234567895")
    item, created = record_scan(user, "7891234567895", scanned_at="2026-12-01T10:00:00Z")
    assert created is True
    item.product = None
    item.save(update_fields=["product"])
    existing, created_again = record_scan(user, "7891234567895", scanned_at="2026-12-01T10:00:00Z", product=product)
    assert created_again is False
    assert existing.id == item.id
    assert existing.product_id == product.id


def test_record_scan_client_scan_id_is_idempotent(user):
    scan_uuid = str(uuid.uuid4())
    first, created = record_scan(user, "7891234567896", client_scan_id=scan_uuid)
    second, created_again = record_scan(user, "7891234567896", client_scan_id=scan_uuid)
    assert created is True
    assert created_again is False
    assert first.id == second.id


def test_build_product_payload_accepts_user_object(user):
    product = make_product(name="Com perfil")
    payload = build_product_payload(product, profile=user)
    assert payload["for_you"]["label"] == "compatible"
    assert payload["safety"]["status"] == "ok"


def test_alternatives_without_categories_returns_empty(auth_client):
    product = make_product(name="Sem categoria")
    response = auth_client.get(f"/products/{product.id}/alternatives/")
    assert response.status_code == 200
    assert response.json()["results"] == []


def test_share_barcode_invalid_is_400(api):
    response = api.get("/share/barcode/123/")
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_share_product_filtered_by_status(api):
    product = make_product(name="Oculto")
    product.status = Product.STATUS_HIDDEN
    product.save(update_fields=["status"])
    response = api.get(f"/share/products/{product.id}/")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Subscriptions edge cases
# ---------------------------------------------------------------------------


def test_has_entitlement_unknown_code_false(user):
    assert subscription_services.has_entitlement(user, "unknown") is False


def test_verify_expired_apple_subscription_is_not_premium(user, auth_client):
    from subscriptions.models import Plan, StoreProduct

    plan = Plan.objects.create(code="expired-plan", name="Plano", entitlements=["family"], family_seats=2)
    StoreProduct.objects.create(plan=plan, provider="app_store", product_id="app.kume.expired")
    # Build a transaction already expired
    from tests.helpers import fake_apple_transaction

    transaction = fake_apple_transaction(user, "app.kume.expired", expires_in_days=-1)
    response = auth_client.post(
        "/premium/verify/",
        {"provider": "app_store", "signed_transaction": "fake-apple:" + json.dumps(transaction)},
        format="json",
    )
    assert response.status_code == 200
    assert response.json()["is_premium"] is False
    assert response.json()["subscription"]["status"] == "expired"


def test_google_verify_expired_state(user, auth_client):
    from subscriptions.models import Plan, StoreProduct

    plan = Plan.objects.create(code="google-expired", name="Plano", entitlements=["insights"], family_seats=0)
    StoreProduct.objects.create(plan=plan, provider="google_play", product_id="kume.expired", base_plan_id="monthly")
    token = fake_google_token(user, "kume.expired", state="SUBSCRIPTION_STATE_EXPIRED")
    response = auth_client.post("/premium/verify/", {"provider": "google_play", "purchase_token": token}, format="json")
    assert response.status_code == 200
    assert response.json()["is_premium"] is False
    assert response.json()["subscription"]["status"] == "expired"


def test_restore_with_no_items_returns_existing_entitlements(user, auth_client):
    give_premium(user, entitlements=("family",))
    response = auth_client.post("/premium/restore/", {"provider": "app_store", "transactions": []}, format="json")
    assert response.status_code == 200
    assert response.json()["restored"] == 0
    assert response.json()["is_premium"] is True


def test_apple_webhook_unknown_subscription_still_processed(api):
    notification = {
        "notificationUUID": "unknown-sub-notif",
        "notificationType": "DID_RENEW",
        "originalTransactionId": "does-not-exist",
    }
    response = api.post(
        "/premium/webhooks/app-store/",
        {"signedPayload": "fake-apple:" + json.dumps(notification)},
        format="json",
    )
    assert response.status_code == 200
    assert response.json()["processed"] is True


def test_apple_webhook_nested_transaction_and_missing_signed_payload(api, user, auth_client):
    from subscriptions.models import Plan, StoreProduct
    from tests.helpers import fake_apple_transaction

    plan = Plan.objects.create(code="nested", name="Nested", entitlements=["offline"])
    StoreProduct.objects.create(plan=plan, provider="app_store", product_id="app.kume.nested")
    transaction = fake_apple_transaction(user, "app.kume.nested")
    signed_tx = "fake-apple:" + json.dumps(transaction)
    auth_client.post("/premium/verify/", {"provider": "app_store", "signed_transaction": signed_tx}, format="json")

    nested = {
        "notificationUUID": "nested-1",
        "notificationType": "REFUND",
        "data": {"bundleId": "app.kume", "signedTransactionInfo": signed_tx},
    }
    response = api.post(
        "/premium/webhooks/app-store/",
        {"signedPayload": "fake-apple:" + json.dumps(nested)},
        format="json",
    )
    assert response.status_code == 200
    assert subscription_services.has_entitlement(user, "offline") is False

    missing = api.post("/premium/webhooks/app-store/", {}, format="json")
    assert missing.status_code == 400


def test_google_webhook_package_mismatch_and_unknown_token(api, settings):
    import base64

    rtdn = {"version": "1.0", "packageName": "com.other.app", "subscriptionNotification": {"purchaseToken": "x"}}
    envelope = {"message": {"messageId": "m-mismatch", "data": base64.b64encode(json.dumps(rtdn).encode()).decode()}}
    response = api.post("/premium/webhooks/google-play/", envelope, format="json", HTTP_AUTHORIZATION="Bearer fake")
    assert response.status_code == 400

    rtdn_unknown = {
        "version": "1.0",
        "packageName": settings.GOOGLE_PLAY_PACKAGE_NAME,
        "subscriptionNotification": {"purchaseToken": "unknown-token"},
    }
    envelope_unknown = {
        "message": {"messageId": "m-unknown", "data": base64.b64encode(json.dumps(rtdn_unknown).encode()).decode()}
    }
    response = api.post("/premium/webhooks/google-play/", envelope_unknown, format="json", HTTP_AUTHORIZATION="Bearer fake")
    assert response.status_code == 204


def test_google_webhook_updates_existing_subscription(user, auth_client, api, settings):
    import base64

    from subscriptions.models import Plan, StoreProduct, Subscription

    plan = Plan.objects.create(code="gwh", name="GWH", entitlements=["insights"])
    StoreProduct.objects.create(plan=plan, provider="google_play", product_id="kume.gwh", base_plan_id="monthly")
    token = fake_google_token(user, "kume.gwh", state="SUBSCRIPTION_STATE_EXPIRED")
    subscription = Subscription.objects.create(
        user=user,
        provider="google_play",
        product_id="kume.gwh",
        plan=plan,
        purchase_token=token,
        status="active",
        expires_at=timezone.now(),
    )
    rtdn = {
        "version": "1.0",
        "packageName": settings.GOOGLE_PLAY_PACKAGE_NAME,
        "subscriptionNotification": {"notificationType": 13, "purchaseToken": token},
    }
    envelope = {"message": {"messageId": "m-update", "data": base64.b64encode(json.dumps(rtdn).encode()).decode()}}
    response = api.post("/premium/webhooks/google-play/", envelope, format="json", HTTP_AUTHORIZATION="Bearer fake")
    assert response.status_code == 204
    subscription.refresh_from_db()
    assert subscription.status == "expired"


# ---------------------------------------------------------------------------
# Misc: notifications/tasks and contribution serialization
# ---------------------------------------------------------------------------


def test_notify_user_with_push_disabled_setting(auth_client, user):
    user.settings.push_enabled = False
    user.settings.save()
    notification, created = notify_user(user, type="quiet", title="Silencioso", body="...")
    assert created is True
    assert notification.user_id == user.id


def test_submission_review_queue_serialization_with_photos(user):
    from contributions.services import serialize_submission_admin

    submission = Submission.objects.create(user=user, barcode="7890000000999", status="in_review", extracted_data={"name": "X"})
    payload = serialize_submission_admin(submission)
    assert payload["user"]["id"] == str(user.id)
    assert payload["photos"] == []
    assert payload["reviews"] == []
    assert "extraction" not in payload
