import pytest
from django.apps import apps
from django.db import models

from catalog.codes import canonical_additive_code, normalize_barcode
from catalog.models import Additive
from content.models import Category
from contributions.models import ProductRequest, Submission
from library.models import ScanHistoryItem
from tests.helpers import client_for, give_premium, make_product

OUR_APPS = {
    "core",
    "accounts",
    "content",
    "catalog",
    "scoring",
    "library",
    "contributions",
    "sharing",
    "notifications",
    "subscriptions",
    "family",
    "insights",
    "offline",
    "gamification",
    "ledger",
    "backoffice",
}


def test_every_domain_model_uses_uuid_primary_key():
    checked = 0
    for app_label in sorted(OUR_APPS):
        app_config = apps.get_app_config(app_label)
        for model in app_config.get_models():
            pk = model._meta.pk
            assert isinstance(pk, models.UUIDField), f"{model._meta.label}.{pk.name} is not UUIDField"
            assert pk.primary_key is True
            assert not isinstance(pk, models.AutoField)
            checked += 1
            for field in model._meta.local_many_to_many:
                through = field.remote_field.through
                if through is not None and not through._meta.auto_created:
                    assert isinstance(through._meta.pk, models.UUIDField), f"{through._meta.label} through PK is not UUID"
    assert checked >= 30


def test_normalize_barcode_accepts_lengths_and_pads_upc():
    assert normalize_barcode("7891234567890") == "7891234567890"
    assert normalize_barcode("789 1234 567890") == "7891234567890"
    assert normalize_barcode("012345678905") == "0012345678905"
    assert normalize_barcode("12345678") == "12345678"
    assert normalize_barcode("12345678901234") == "12345678901234"


@pytest.mark.parametrize("value", ["", "abc", "123", "1234567890"])
def test_normalize_barcode_rejects_invalid(value):
    with pytest.raises(ValueError):
        normalize_barcode(value)


def test_canonical_additive_code_variants():
    assert canonical_additive_code("INS 621") == "INS 621"
    assert canonical_additive_code("ins621") == "INS 621"
    assert canonical_additive_code("E621") == "INS 621"
    assert canonical_additive_code("en:e621") == "INS 621"
    assert canonical_additive_code("621") == "INS 621"
    assert canonical_additive_code("  e211 ") == "INS 211"


@pytest.fixture
def category():
    return Category.objects.create(slug="biscoitos", name="Biscoitos", off_tags=["en:biscuits"])


@pytest.fixture
def product(category):
    return make_product(
        name="Club Social Integral",
        brand="Club Social",
        barcode="7891234567890",
        grade="c",
        nova=3,
        additives=["INS 621"],
        allergens=["gluten"],
        nutrition={"proteins_100g": 5, "sugars_100g": 12, "salt_100g": 1.2, "energy_kcal_100g": 450},
        categories=[category],
    )


def test_barcode_public_payload_has_no_personal_fields(api, product, category):
    response = api.get("/products/barcode/7891234567890/")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(product.id)
    assert body["barcode"] == "7891234567890"
    assert body["name"] == "Club Social Integral"
    assert body["brand"] == "Club Social"
    assert body["quantity"] == "144 g"
    assert body["quality"] == {"score": 54, "label": "regular"}
    assert "for_you" not in body
    assert "safety" not in body
    assert body["share_url"] == f"https://kume.app/p/{product.slug}-{product.id}"
    assert body["source"]["name"] == "Open Food Facts"
    assert body["additives"] == ["INS 621"]
    assert body["allergens_present"] == ["gluten"]
    assert body["ingredients"][0]["text"] == "Farinha de trigo"


def test_barcode_with_token_adds_personal_scores_and_history(auth_client, user, product, category):
    response = auth_client.get("/products/barcode/7891234567890/")
    assert response.status_code == 200
    body = response.json()
    assert body["for_you"]["percent"] == 100
    assert body["for_you"]["label"] == "compatible"
    assert body["safety"] == {"status": "ok", "alerts": []}
    assert ScanHistoryItem.objects.filter(user=user, barcode="7891234567890").count() == 1
    assert ScanHistoryItem.objects.get().product_id == product.id


def test_barcode_with_token_and_allergy_has_safety_alert(auth_client, user, product):
    auth_client.put(
        "/users/profile/",
        {"goal": "healthy_eating", "allergies": ["gluten"], "avoid_additives": ["INS 621"], "restrictions": []},
        format="json",
    )
    body = auth_client.get("/products/barcode/7891234567890/").json()
    assert body["safety"]["status"] == "alert"
    assert body["safety"]["alerts"][0]["type"] == "allergy"
    assert body["for_you"]["label"] == "avoid"


def test_barcode_with_invalid_token_is_401(api, product):
    api.credentials(HTTP_AUTHORIZATION="Bearer broken")
    response = api.get("/products/barcode/7891234567890/")
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


def test_unknown_barcode_404_and_queue_status(api, make_user):
    response = api.get("/products/barcode/7890000000000/")
    assert response.status_code == 404
    assert response.json()["code"] == "PRODUCT_NOT_FOUND"
    assert response.json()["queue_status"] == "none"

    owner = make_user()
    ProductRequest.objects.create(barcode="7890000000001", status=ProductRequest.STATUS_QUEUED, demand_count=1)
    response = api.get("/products/barcode/7890000000001/")
    assert response.status_code == 404
    assert response.json()["queue_status"] == "queued"

    ProductRequest.objects.create(barcode="7890000000002", status=ProductRequest.STATUS_IN_REVIEW, demand_count=1)
    assert api.get("/products/barcode/7890000000002/").json()["queue_status"] == "in_review"

    Submission.objects.create(user=owner, barcode="7890000000003", status=Submission.STATUS_ESCALATED)
    response = api.get("/products/barcode/7890000000003/")
    assert response.status_code == 404
    assert response.json()["queue_status"] == "in_review"


def test_invalid_barcode_400(api):
    response = api.get("/products/barcode/123/")
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_for_you_anonymous_endpoint(api, product):
    response = api.post(
        "/products/barcode/7891234567890/for-you/",
        {"goal": "weight_loss", "allergies": ["gluten"], "avoid_additives": ["INS 621"], "restrictions": []},
        format="json",
    )
    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) == {"for_you", "safety"}
    assert body["for_you"]["label"] == "avoid"
    assert body["safety"]["status"] == "alert"
    assert not ScanHistoryItem.objects.exists()

    nested = api.post("/products/barcode/7891234567890/for-you/", {"profile": {"goal": "muscle_gain"}}, format="json")
    assert nested.status_code == 200
    assert "for_you" in nested.json()


def test_for_you_unknown_product_has_queue_status(api):
    response = api.post("/products/barcode/7890000000009/for-you/", {"goal": "muscle_gain"}, format="json")
    assert response.status_code == 404
    assert response.json()["code"] == "PRODUCT_NOT_FOUND"
    assert response.json()["queue_status"] == "none"


def test_product_detail_and_ingredients(auth_client, product):
    detail = auth_client.get(f"/products/{product.id}/")
    assert detail.status_code == 200
    assert detail.json()["for_you"]["percent"] == 100
    assert "safety" in detail.json()

    ingredients = auth_client.get(f"/products/{product.id}/ingredients/")
    assert ingredients.status_code == 200
    assert ingredients.json()["additives"] == ["INS 621"]
    assert ingredients.json()["ingredients"][0]["text"] == "Farinha de trigo"
    assert ingredients.json()["allergens_present"] == ["gluten"]


def test_product_not_found_by_id(auth_client):
    import uuid

    response = auth_client.get(f"/products/{uuid.uuid4()}/")
    assert response.status_code == 404
    assert response.json()["code"] == "PRODUCT_NOT_FOUND"


def test_additive_detail_normalizes_code(auth_client, product):
    Additive.objects.filter(code="INS 621").update(
        name="Glutamato monossódico",
        description="Realçador de sabor",
        risk_level="moderate",
        aliases=["E621"],
    )
    for code in ("INS 621", "E621", "621"):
        response = auth_client.get(f"/products/additives/{code}/")
        assert response.status_code == 200, code
        assert response.json()["code"] == "INS 621"
        assert response.json()["name"] == "Glutamato monossódico"

    missing = auth_client.get("/products/additives/E999/")
    assert missing.status_code == 404
    assert missing.json()["code"] == "ADDITIVE_NOT_FOUND"


def test_compare_products(auth_client, product, category):
    other = make_product(name="Outro", brand="Marca", barcode="7891234567891", grade="a", nova=1, categories=[category])
    response = auth_client.get(f"/products/compare/?ids={product.id},{other.id}")
    assert response.status_code == 200
    results = response.json()["results"]
    assert [item["id"] for item in results] == [str(product.id), str(other.id)]
    assert results[1]["quality"]["score"] == 90

    invalid = auth_client.get(f"/products/compare/?ids={product.id}")
    assert invalid.status_code == 400
    assert invalid.json()["code"] == "VALIDATION_ERROR"

    bad_uuid = auth_client.get("/products/compare/?ids=abc,def")
    assert bad_uuid.status_code == 400

    missing = auth_client.get(f"/products/compare/?ids={product.id},00000000-0000-0000-0000-000000000000")
    assert missing.status_code == 404
    assert missing.json()["code"] == "PRODUCT_NOT_FOUND"


def test_search_products(auth_client, product, category):
    make_product(name="Arroz Integral", brand="Camil", barcode="7891234567892", categories=[category])
    response = auth_client.get("/products/search/?q=club")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    assert body["results"][0]["id"] == str(product.id)
    assert "for_you" in body["results"][0]

    by_category = auth_client.get("/products/search/?category=biscoitos")
    assert by_category.status_code == 200
    assert by_category.json()["count"] == 2

    page = auth_client.get("/products/search/?page=99")
    assert page.status_code == 404


def test_alternatives_and_premium_gate(auth_client, user, product, category):
    make_product(
        name="Integral Melhor",
        brand="Marca",
        barcode="7891234567893",
        grade="a",
        nova=1,
        nutrition={"proteins_100g": 20, "sugars_100g": 2, "salt_100g": 0.2, "energy_kcal_100g": 300},
        categories=[category],
    )
    response = auth_client.get(f"/products/{product.id}/alternatives/")
    assert response.status_code == 200
    results = response.json()["results"]
    assert [item["name"] for item in results] == ["Integral Melhor"]
    assert results[0]["for_you"]["label"] == "compatible"

    gated = auth_client.get(f"/products/{product.id}/alternatives/?filter=more_protein")
    assert gated.status_code == 403
    assert gated.json()["code"] == "PREMIUM_REQUIRED"

    unknown = auth_client.get(f"/products/{product.id}/alternatives/?filter=unknown")
    assert unknown.status_code == 400

    give_premium(user, entitlements=("advanced_filters",))
    allowed = auth_client.get(f"/products/{product.id}/alternatives/?filter=more_protein,less_sugar")
    assert allowed.status_code == 200
    assert [item["name"] for item in allowed.json()["results"]] == ["Integral Melhor"]


def test_alternatives_filters_exclude_not_better(auth_client, user, product, category):
    make_product(
        name="Pouca Proteína",
        brand="Marca",
        barcode="7891234567894",
        grade="a",
        nutrition={"proteins_100g": 1, "sugars_100g": 2},
        categories=[category],
    )
    auth_client = client_for(user)
    give_premium(user, entitlements=("advanced_filters",))
    response = auth_client.get(f"/products/{product.id}/alternatives/?filter=more_protein")
    assert response.status_code == 200
    assert response.json()["results"] == []


def test_share_product_public_never_has_for_you(auth_client, product):
    response = auth_client.get(f"/share/products/{product.id}/")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(product.id)
    assert "for_you" not in body
    assert "safety" not in body
    assert body["quality"] == {"score": 54, "label": "regular"}


def test_share_og_image_and_etag(api, product):
    response = api.get(f"/share/products/{product.id}/og-image/")
    assert response.status_code == 200
    assert response["Content-Type"] == "image/png"
    assert response.content.startswith(b"\x89PNG")
    etag = response["ETag"]
    assert etag

    cached = api.get(f"/share/products/{product.id}/og-image/", HTTP_IF_NONE_MATCH=etag)
    assert cached.status_code == 304


def test_share_barcode_redirects_to_canonical_url(api, product):
    response = api.get("/share/barcode/7891234567890/")
    assert response.status_code == 302
    assert response["Location"] == f"https://kume.app/p/{product.slug}-{product.id}"

    missing = api.get("/share/barcode/7890000000099/")
    assert missing.status_code == 404
    assert missing.json()["code"] == "PRODUCT_NOT_FOUND"


def test_share_product_not_found(api):
    import uuid

    response = api.get(f"/share/products/{uuid.uuid4()}/")
    assert response.status_code == 404
    assert response.json()["code"] == "PRODUCT_NOT_FOUND"


def test_share_events(auth_client, product):
    response = auth_client.post("/share/events/", {"product_id": str(product.id), "channel": "whatsapp"}, format="json")
    assert response.status_code == 201
    assert "id" in response.json()

    invalid_channel = auth_client.post("/share/events/", {"product_id": str(product.id), "channel": "fax"}, format="json")
    assert invalid_channel.status_code == 400

    import uuid

    missing = auth_client.post("/share/events/", {"product_id": str(uuid.uuid4()), "channel": "whatsapp"}, format="json")
    assert missing.status_code == 404
