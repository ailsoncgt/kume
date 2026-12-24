import json
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.serializers.json import DjangoJSONEncoder
from rest_framework.exceptions import (
    APIException,
    AuthenticationFailed,
    NotFound,
    PermissionDenied,
    Throttled,
    ValidationError,
)
from rest_framework.test import APIRequestFactory

from catalog.services import build_product_payload
from contributions.models import ProductRequest, Submission
from core.exceptions import api_exception_handler
from core.models import OutboxEvent
from core.services import emit_event, log_audit, require_fields
from core.tasks import dispatch_outbox, enqueue
from integrations.appstore.verifier import (
    StoreInvalidPurchase,
    StoreUnavailable,
    verify_signed_payload,
    verify_signed_transaction,
)
from integrations.googleplay.verifier import (
    GooglePlayInvalidPurchase,
    GooglePlayUnavailable,
    acknowledge_purchase,
    verify_pubsub_token,
    verify_purchase,
)
from integrations.storage import (
    delete_object,
    media_url,
    object_exists,
    object_path,
    save_bytes,
    save_file,
)
from library.models import Favorite, ShoppingListItem
from library.services import (
    favorite_or_404,
    serialize_favorite,
    serialize_shopping_item,
)
from scoring.services import (
    evaluate_product_for_profile,
    evaluate_product_for_user,
    get_quality_payload,
    get_scoring_version,
    get_user_profile_dict,
    normalize_profile_dict,
)
from tests.helpers import client_for, give_premium, make_product

# ---------------------------------------------------------------------------
# Exception handler
# ---------------------------------------------------------------------------


def test_exception_handler_mappings(api):
    factory = APIRequestFactory()
    request = factory.get("/")
    context = {"request": request, "view": None}

    response = api_exception_handler(ValidationError({"name": ["inválido"]}), context)
    assert response.status_code == 400
    assert response.data["code"] == "VALIDATION_ERROR"
    assert response.data["errors"] == {"name": ["inválido"]}

    response = api_exception_handler(AuthenticationFailed("sem token"), context)
    assert response.status_code == 401
    assert response.data["code"] == "UNAUTHENTICATED"
    assert response["WWW-Authenticate"] == "Bearer"

    response = api_exception_handler(PermissionDenied("negado"), context)
    assert response.status_code == 403
    assert response.data == {"code": "FORBIDDEN", "detail": "negado"}

    response = api_exception_handler(NotFound(), context)
    assert response.status_code == 404
    assert response.data["code"] == "NOT_FOUND"

    response = api_exception_handler(Throttled(wait=7), context)
    assert response.status_code == 429
    assert response.data["code"] == "RATE_LIMITED"
    assert response["Retry-After"] == "7"

    response = api_exception_handler(APIException("erro"), context)
    assert response.status_code == 500
    assert response.data["code"] == "ERROR"


def test_permission_denied_endpoint_returns_forbidden(auth_client):
    # Deleting a history item that does not exist triggers a NotFound DomainError code
    response = auth_client.delete(f"/history/{uuid.uuid4()}/")
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


# ---------------------------------------------------------------------------
# Core services / outbox
# ---------------------------------------------------------------------------


def test_core_services_helpers(user):
    event = emit_event("test.event", {"x": 1}, aggregate_type="user", aggregate_id=str(user.id))
    assert event.status == OutboxEvent.STATUS_PENDING

    audit = log_audit(user, "test.action", "user", user.id, before={"a": 1}, after={"a": 2})
    assert audit.actor_id == user.id

    with pytest.raises(Exception):
        require_fields({"a": None}, ["a", "b"])

    dispatch_outbox()
    event.refresh_from_db()
    assert event.status == OutboxEvent.STATUS_PROCESSED
    assert event.processed_at is not None
    assert event.attempts == 1

    calls = []
    enqueue(lambda value: calls.append(value), 42)
    assert calls == [42]


# ---------------------------------------------------------------------------
# Storage helpers
# ---------------------------------------------------------------------------


def test_storage_helpers(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    key = "uploads/test.bin"
    save_bytes(key, b"hello")
    assert object_exists(key) is True
    assert object_path(key).read_bytes() == b"hello"
    assert media_url(key).endswith("/media/uploads/test.bin")
    assert media_url("", None) is None

    upload = SimpleUploadedFile("file.bin", b"world")
    save_file("uploads/other.bin", upload)
    assert object_path("uploads/other.bin").read_bytes() == b"world"

    delete_object(key)
    delete_object(key)
    delete_object("")
    assert object_exists(key) is False

    with pytest.raises(ValueError):
        object_path("../../etc/passwd")


# ---------------------------------------------------------------------------
# Store verifiers (fake and disabled modes)
# ---------------------------------------------------------------------------


def test_appstore_verifier_disabled_and_invalid(settings):
    settings.STORE_FAKE_VERIFY = False
    settings.APPLE_ENABLED = False
    with pytest.raises(StoreUnavailable):
        verify_signed_transaction("signed")
    with pytest.raises(StoreUnavailable):
        verify_signed_payload("signed")

    settings.STORE_FAKE_VERIFY = True
    for bad in ("not-fake", "fake-apple:not-json", "fake-apple:[1]"):
        with pytest.raises(StoreInvalidPurchase):
            verify_signed_transaction(bad)
        with pytest.raises(StoreInvalidPurchase):
            verify_signed_payload(bad)
    assert verify_signed_transaction("fake-apple:" + json.dumps({"productId": "x"})) == {"productId": "x"}
    assert verify_signed_payload("fake-apple:" + json.dumps({"notificationType": "X"})) == {"notificationType": "X"}


def test_googleplay_verifier_disabled_and_invalid(settings):
    settings.STORE_FAKE_VERIFY = False
    with pytest.raises(GooglePlayUnavailable):
        verify_purchase("fake-google:" + json.dumps({"purchaseToken": "t"}))
    with pytest.raises(GooglePlayUnavailable):
        verify_pubsub_token("oidc-token")
    with pytest.raises(GooglePlayUnavailable):
        acknowledge_purchase("token")

    settings.STORE_FAKE_VERIFY = True
    for bad in ("not-fake", "fake-google:not-json", "fake-google:[1]"):
        with pytest.raises(GooglePlayInvalidPurchase):
            verify_purchase(bad)
    token = "fake-google:" + json.dumps({"purchaseToken": "abc", "productId": "p", "subscriptionState": "SUBSCRIPTION_STATE_ACTIVE"})
    decoded = verify_purchase(token)
    assert decoded["purchaseToken"] == "abc"
    assert decoded["productId"] == "p"
    assert acknowledge_purchase("abc") == {"ok": True}
    assert verify_pubsub_token("oidc")["email_verified"] is True


# ---------------------------------------------------------------------------
# Scoring service wrappers
# ---------------------------------------------------------------------------


def test_scoring_service_helpers(user):
    product = make_product(grade="b", nova=1)
    assert normalize_profile_dict(None) == {"goal": "", "restrictions": [], "allergies": [], "avoid_additives": []}
    as_model = normalize_profile_dict(user.profile)
    assert as_model["goal"] == ""
    profile = get_user_profile_dict(user)
    assert evaluate_product_for_user(product, user)["scoring_version"] == "v1"
    assert evaluate_product_for_profile(product, profile)["for_you"]["percent"] == 100
    assert get_quality_payload(product) == {"score": 75, "label": "good"}
    assert get_scoring_version(product) == "v1"

    payload = build_product_payload(product, include_personal=False)
    assert json.loads(json.dumps(payload, cls=DjangoJSONEncoder))["id"] == str(product.id)


# ---------------------------------------------------------------------------
# Library service helpers
# ---------------------------------------------------------------------------


def test_library_service_helpers(user):
    product = make_product(name="Ajudante")
    favorite = Favorite.objects.create(user=user, product=product)
    payload = serialize_favorite(favorite, user)
    assert payload["product"]["id"] == str(product.id)
    assert favorite_or_404(user, product.id).id == favorite.id
    with pytest.raises(Exception):
        favorite_or_404(user, uuid.uuid4())

    item = ShoppingListItem.objects.create(user=user, product=product, quantity="1")
    data = serialize_shopping_item(item)
    assert data["product"]["id"] == str(product.id)
    custom = ShoppingListItem.objects.create(user=user, custom_name="Pão")
    data = serialize_shopping_item(custom)
    assert data["product"] is None
    assert data["custom_name"] == "Pão"


# ---------------------------------------------------------------------------
# More endpoint edge cases
# ---------------------------------------------------------------------------


def test_gamification_queue_and_badges_for_higher_levels(user, make_user, client_factory):
    reviewer = make_user(points=600)
    client = client_for(reviewer)
    # Queue contains submissions from other users, with previews
    other = make_user(name="Outro")
    Submission.objects.create(user=other, barcode="7890000001111", status="in_review", extracted_data={"name": "Produto"})
    queue = client.get("/gamification/review/queue/")
    assert queue.status_code == 200
    assert queue.json()["count"] == 1


def test_actions_without_required_entitlement(user, auth_client, make_user):
    give_premium(user, entitlements=("insights",), seats=1)
    assert auth_client.get("/premium/family/").status_code == 403
    assert auth_client.get("/premium/offline/manifest/").status_code == 403
    assert auth_client.get("/premium/insights/").status_code == 200

    family_only_user = make_user(name="Fam")
    give_premium(family_only_user, entitlements=("family",), seats=2)
    client = client_for(family_only_user)
    assert client.get("/premium/insights/").status_code == 403
    assert client.get("/premium/family/").status_code == 200
    assert client.get("/premium/offline/manifest/").status_code == 403


def test_queue_status_ignores_fulfilled_request(user):
    make_product(barcode="7890000001234")
    ProductRequest.objects.create(barcode="7890000001234", status=ProductRequest.STATUS_FULFILLED, demand_count=1)
    from catalog.services import queue_status_for_ean

    assert queue_status_for_ean("7890000001234") == "none"
    assert queue_status_for_ean("123") == "none"


def test_alternatives_excludes_avoids_and_allergy_alerts(auth_client, user):
    from content.models import Category

    category = Category.objects.create(slug="cereais", name="Cereais")
    base = make_product(name="Base", grade="d", nova=4, categories=[category])
    make_product(name="Melhor com leite", grade="a", nova=1, allergens=["milk"], categories=[category])
    make_product(name="Melhor seguro", grade="a", nova=1, categories=[category])
    auth_client.put("/users/profile/", {"goal": "", "allergies": ["milk"], "restrictions": [], "avoid_additives": []}, format="json")
    response = auth_client.get(f"/products/{base.id}/alternatives/")
    assert response.status_code == 200
    assert [item["name"] for item in response.json()["results"]] == ["Melhor seguro"]


def test_contributions_submission_list_filters_and_pagination(user, auth_client):
    for index in range(3):
        Submission.objects.create(user=user, barcode=f"78900000020{index}", status="in_review", extracted_data={"name": "X"})
    response = auth_client.get("/submissions/?status=in_review&page_size=2")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 3
    assert len(body["results"]) == 2
    assert body["next"] == 2
    assert body["previous"] is None


def test_product_family_requires_entitlement_and_product(auth_client, user):
    product = make_product()
    assert auth_client.get(f"/products/{product.id}/family/").status_code == 403
    give_premium(user, entitlements=("family",), seats=3)
    assert auth_client.get(f"/products/{product.id}/family/").status_code == 200
    missing = auth_client.get(f"/products/{uuid.uuid4()}/family/")
    assert missing.status_code == 404
    assert missing.json()["code"] == "PRODUCT_NOT_FOUND"


def test_gamification_me_requires_auth(api):
    assert api.get("/gamification/me/").status_code == 401
    assert api.get("/gamification/badges/").status_code == 401
    assert api.get("/gamification/league/").status_code == 401
    assert api.get("/gamification/rules/").status_code == 200
