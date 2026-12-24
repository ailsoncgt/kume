import base64

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from accounts.models import User
from tests.helpers import make_product, make_token

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)


def test_login_requires_bearer(api):
    response = api.get("/users/login/")
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


def test_login_invalid_token(api):
    api.credentials(HTTP_AUTHORIZATION="Bearer not-a-valid-token")
    response = api.get("/users/login/")
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


def test_login_malformed_header(api):
    api.credentials(HTTP_AUTHORIZATION="Token abc")
    response = api.get("/users/login/")
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


def test_login_404_when_token_valid_but_no_account(api):
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {make_token('ghost-uid', email='ghost@example.com', name='Ghost')}")
    response = api.get("/users/login/")
    assert response.status_code == 404
    assert response.json()["code"] == "USER_NOT_FOUND"


def test_login_200_returns_payload(user, auth_client):
    response = auth_client.get("/users/login/")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(user.id)
    assert body["email"] == user.email
    assert body["country"] is None
    assert body["plan"]["is_premium"] is False
    assert set(body["plan"]["entitlements"]) == {"family", "insights", "offline", "advanced_filters"}
    assert body["level"]["code"] == "novato"
    assert body["flags"]["profile_complete"] is False
    assert body["billing_ids"]["app_account_token"]
    assert body["billing_ids"]["obfuscated_account_id"]


def test_login_inactive_account_forbidden(make_user, client_factory):
    user = make_user()
    user.is_active = False
    user.save(update_fields=["is_active"])
    response = client_factory(user).get("/users/login/")
    assert response.status_code == 403
    assert response.json()["code"] == "ACCOUNT_DISABLED"


@pytest.mark.django_db
def test_signup_creates_account_and_local_scans(api):
    token = make_token("firebase-new-1", email="ana@example.com", name="Ana Firebase")
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    payload = {
        "name": "Ana",
        "email": "ana@example.com",
        "country": "BR",
        "profile": {
            "goal": "muscle_gain",
            "restrictions": ["lactose"],
            "allergies": ["milk"],
            "avoid_additives": ["INS 621", "e211"],
        },
        "local_scans": [{"barcode": "7891234567890", "scanned_at": "2026-12-22T10:00:00Z"}],
    }
    response = api.post("/users/", payload, format="json")
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Ana"
    assert body["country"] == "BR"
    assert body["profile"]["goal"] == "muscle_gain"
    assert body["profile"]["avoid_additives"] == ["INS 621", "INS 211"]
    user = User.objects.get(firebase_uid="firebase-new-1")
    assert user.handle
    assert user.sign_in_provider == "password"
    assert user.scan_history.count() == 1
    assert user.scan_history.first().product is None
    assert user.scan_history.first().scanned_at.isoformat() == "2026-12-22T10:00:00+00:00"

    # Calling signup again returns 200 with the same user (idempotent)
    second = api.post("/users/", {"name": "Outro nome"}, format="json")
    assert second.status_code == 200
    assert second.json()["id"] == body["id"]
    assert User.objects.filter(firebase_uid="firebase-new-1").count() == 1


def test_signup_uses_token_claims_when_body_omits_them(api):
    token = make_token("firebase-new-2", email="relay@privaterelay.appleid.com", name="Apple Name", provider="apple.com")
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    response = api.post("/users/", {"country": "BR"}, format="json")
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Apple Name"
    assert body["email"] == "relay@privaterelay.appleid.com"
    assert User.objects.get(firebase_uid="firebase-new-2").sign_in_provider == "apple.com"


def test_signup_validates_country_and_profile(api):
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {make_token('firebase-new-3', email='x@example.com')}")
    response = api.post("/users/", {"name": "X", "country": "Brasil"}, format="json")
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert "country" in response.json()["errors"]

    response = api.post("/users/", {"name": "X", "profile": {"restrictions": "lactose"}}, format="json")
    assert response.status_code == 400
    assert "restrictions" in response.json()["errors"]


def test_patch_user_name(auth_client, user):
    response = auth_client.patch("/users/", {"name": "Ana Maria"}, format="json")
    assert response.status_code == 200
    assert response.json()["name"] == "Ana Maria"
    user.refresh_from_db()
    assert user.name == "Ana Maria"


def test_profile_get_put_and_version_increment(auth_client, user):
    get_response = auth_client.get("/users/profile/")
    assert get_response.status_code == 200
    assert get_response.json()["goal"] == ""

    put_response = auth_client.put(
        "/users/profile/",
        {"goal": "weight_loss", "restrictions": ["LACTOSE"], "allergies": ["Milk"], "avoid_additives": ["e621"]},
        format="json",
    )
    assert put_response.status_code == 200
    body = put_response.json()
    assert body["goal"] == "weight_loss"
    assert body["restrictions"] == ["lactose"]
    assert body["allergies"] == ["milk"]
    assert body["avoid_additives"] == ["INS 621"]
    user.profile.refresh_from_db()
    assert user.profile.version == 2

    bad = auth_client.put("/users/profile/", {"goal": "x", "allergies": [1]}, format="json")
    assert bad.status_code == 400


def test_settings_patch(auth_client, user):
    response = auth_client.patch(
        "/users/settings/",
        {"language": "en", "push_enabled": False, "hide_name_in_league": True, "privacy": {"analytics": False}},
        format="json",
    )
    assert response.status_code == 200
    assert response.json() == {
        "language": "en",
        "push_enabled": False,
        "hide_name_in_league": True,
        "privacy": {"analytics": False},
    }
    user.refresh_from_db()
    assert user.language == "en"
    bad = auth_client.patch("/users/settings/", {"push_enabled": "no"}, format="json")
    assert bad.status_code == 400


def test_profile_photo_base64_and_multipart(auth_client, user):
    encoded = base64.b64encode(PNG_1X1).decode()
    response = auth_client.post("/users/profile-photo", {"photo": f"data:image/png;base64,{encoded}"}, format="json")
    assert response.status_code == 200
    url = response.json()["profile_photo_url"]
    assert "/media/profile_photos/" in url
    user.refresh_from_db()
    assert user.profile_photo.startswith("profile_photos/")

    upload = SimpleUploadedFile("photo.png", PNG_1X1, content_type="image/png")
    response = auth_client.post("/users/profile-photo", {"photo": upload}, format="multipart")
    assert response.status_code == 200
    user.refresh_from_db()
    assert user.profile_photo.endswith(".png")

    bad = auth_client.post("/users/profile-photo", {"photo": "data:text/plain;base64,aGk="}, format="json")
    assert bad.status_code == 400
    missing = auth_client.post("/users/profile-photo", {}, format="json")
    assert missing.status_code == 400


def test_delete_account_removes_user_and_related_data(auth_client, user):
    from library.models import Favorite

    product = make_product()
    Favorite.objects.create(user=user, product=product)
    response = auth_client.delete("/users/delete")
    assert response.status_code == 204
    assert not User.objects.filter(pk=user.pk).exists()
    assert not Favorite.objects.filter(user_id=user.pk).exists()

    # Same token is no longer valid for a registered endpoint
    second = auth_client.get("/users/profile/")
    assert second.status_code == 401
    assert second.json()["code"] == "UNAUTHENTICATED"


def test_unauthenticated_endpoints_401(api):
    for method, path in [
        ("get", "/users/profile/"),
        ("get", "/history/"),
        ("get", "/gamification/me/"),
        ("get", "/premium/entitlements/"),
        ("get", "/admin/requests/"),
    ]:
        response = getattr(api, method)(path)
        assert response.status_code == 401, path
        assert response.json()["code"] == "UNAUTHENTICATED"
