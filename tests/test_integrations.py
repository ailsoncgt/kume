
import httpx
import pytest

from catalog.models import Product
from catalog.services import fetch_and_ingest_off
from content.models import Category
from integrations.firebase.auth import FirebaseTokenError, verify_id_token
from integrations.openfoodfacts import client as off_client
from integrations.openfoodfacts.client import (
    OFFNotFound,
    OFFRateLimited,
    OFFUnavailable,
    fetch_product,
)
from integrations.openfoodfacts.mapper import map_off_product
from tests.helpers import make_token

RAW_OFF = {
    "code": "7891234567890",
    "product_name": "Biscoito Integral",
    "brands": "Marca Boa, Outra Marca",
    "quantity": "200 g",
    "categories_tags": ["en:snacks", "en:biscuits"],
    "ingredients_text": "farinha integral, açúcar mascavo, sal",
    "ingredients": [
        {"text": "Farinha integral", "id": "en:wholemeal-flour"},
        {"text": "Açúcar mascavo", "id": "en:brown-sugar"},
    ],
    "additives_tags": ["en:e621"],
    "allergens_tags": ["en:milk", "en:gluten"],
    "traces_tags": ["en:soybeans"],
    "nutriscore_grade": "b",
    "nova_group": 3,
    "nutriments": {
        "proteins_100g": 9.5,
        "sugars_100g": "12",
        "energy-kcal_100g": 410,
        "salt_100g": 0.8,
    },
    "ingredients_analysis_tags": ["en:vegan", "en:vegetarian"],
    "image_front_url": "https://images.openfoodfacts.org/front.jpg",
    "image_ingredients_url": "https://images.openfoodfacts.org/ingredients.jpg",
    "last_modified_t": 1700000000,
    "lang": "pt",
}


# ---------------------------------------------------------------------------
# OFF mapper
# ---------------------------------------------------------------------------


def test_map_off_product_full():
    from datetime import datetime, timezone

    mapped = map_off_product(RAW_OFF)
    assert mapped["barcode"] == "7891234567890"
    assert mapped["name"] == "Biscoito Integral"
    assert mapped["brand"] == "Marca Boa"
    assert mapped["quantity"] == "200 g"
    assert mapped["categories_tags"] == ["snacks", "biscuits"]
    assert mapped["ingredients_text"] == "farinha integral, açúcar mascavo, sal"
    assert mapped["ingredients"][0] == {"position": 1, "text": "Farinha integral", "is_additive": False}
    assert mapped["additives"] == ["INS 621"]
    assert mapped["allergens"] == ["milk", "gluten"]
    assert mapped["traces"] == ["soybeans"]
    assert mapped["nutrition"]["proteins_100g"] == 9.5
    assert mapped["nutrition"]["sugars_100g"] == 12.0
    assert mapped["nutrition"]["energy_kcal_100g"] == 410.0
    assert mapped["attributes"] == {
        "nutriscore_grade": "b",
        "nova_group": 3,
        "vegan": True,
        "vegetarian": True,
    }
    assert mapped["image_urls"] == [
        "https://images.openfoodfacts.org/front.jpg",
        "https://images.openfoodfacts.org/ingredients.jpg",
    ]
    assert mapped["source_updated_at"] == datetime.fromtimestamp(1700000000, tz=timezone.utc)
    assert mapped["lang"] == "pt"


def test_map_off_product_v3_6_nutrition_schema():
    raw = {
        "code": "3017620422003",
        "product_name": "Nutella",
        "nutriments": {},
        "nutrition": {
            "aggregated_set": {
                "nutrients": {
                    "energy-kcal": {"value": 539, "unit": "kcal", "source_per": "100g"},
                    "proteins": {"value": 6.3, "unit": "g", "source_per": "100g"},
                    "sugars": {"value": 56300, "unit": "mg", "source_per": "100g"},
                    "salt": {"value": 0.107, "unit": "g", "source_per": "100g"},
                    "fat": {"value": "bad", "unit": "g", "source_per": "100g"},
                    "sodium": {"value_computed": 0.05, "unit": "g", "source_per": "100g"},
                    "fiber": {"value": 9.9, "unit": "g", "source_per": "1 serving"},
                }
            }
        },
    }
    mapped = map_off_product(raw)
    assert mapped["nutrition"] == {
        "energy_kcal_100g": 539.0,
        "proteins_100g": 6.3,
        "sugars_100g": 56.3,
        "salt_100g": 0.107,
        "sodium_100g": 0.05,
    }
    assert mapped["name"] == "Nutella"


def test_map_off_product_v3_6_nutrition_input_sets_fallback():
    raw = {
        "code": "7891234567890",
        "product_name": "Produto",
        "nutrition": {
            "input_sets": [
                {"per": "serving", "nutrients": {"proteins": {"value": 1, "unit": "g"}}},
                {"per": "100g", "nutrients": {"proteins": {"value": 9, "unit": "g"}, "sugars": {"value": 4, "unit": "g"}}},
            ]
        },
    }
    mapped = map_off_product(raw)
    assert mapped["nutrition"] == {"proteins_100g": 9.0, "sugars_100g": 4.0}


def test_map_off_product_minimal_uses_fallbacks():
    mapped = map_off_product({"code": "7891234567890", "ingredients_text": "arroz, feijão"})
    assert mapped["name"] == "Produto sem nome"
    assert mapped["brand"] == ""
    assert mapped["ingredients"] == [
        {"position": 1, "text": "arroz", "is_additive": False},
        {"position": 2, "text": "feijão", "is_additive": False},
    ]
    assert mapped["additives"] == []
    assert mapped["allergens"] == []
    assert mapped["attributes"] == {"nova_group": None}
    assert mapped["nutrition"] == {}
    assert mapped["source_updated_at"] is None


def test_map_off_product_pads_upc_and_rejects_garbage():
    mapped = map_off_product({"code": "012345678905", "product_name": "UPC"})
    assert mapped["barcode"] == "0012345678905"
    with pytest.raises(ValueError):
        map_off_product(["not", "a", "dict"])  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        map_off_product({"code": "123"})


# ---------------------------------------------------------------------------
# OFF HTTP client
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, status_code=200, payload=None, json_error=False):
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError("invalid json")
        return self._payload


def patch_off_client(monkeypatch, *, response=None, exc=None):
    calls = {}

    class FakeClient:
        def __init__(self, **kwargs):
            calls["init"] = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, params=None):
            calls["url"] = url
            calls["params"] = params
            if exc is not None:
                raise exc
            return response

    monkeypatch.setattr(off_client.httpx, "Client", FakeClient)
    return calls


def test_fetch_product_success_builds_v3_request(monkeypatch):
    calls = patch_off_client(
        monkeypatch,
        response=FakeResponse(200, {"status": "success", "product": {"code": "7891234567890", "product_name": "X"}}),
    )
    product = fetch_product("7891234567890")
    assert product["product_name"] == "X"
    assert calls["url"].endswith("/api/v3.6/product/7891234567890.json")
    assert calls["params"]["product_type"] == "food"
    assert "product_name" in calls["params"]["fields"]
    assert calls["init"]["headers"]["User-Agent"].startswith("Kume/")


@pytest.mark.parametrize(
    "response,expected",
    [
        (FakeResponse(404), OFFNotFound),
        (FakeResponse(429), OFFRateLimited),
        (FakeResponse(503), OFFUnavailable),
        (FakeResponse(500), OFFUnavailable),
        (FakeResponse(302), OFFNotFound),
        (FakeResponse(400), OFFUnavailable),
        (FakeResponse(200, {"status": "failure", "result": {"id": "product_not_found"}}), OFFNotFound),
        (FakeResponse(200, {"status": "failure"}), OFFNotFound),
        (FakeResponse(200, {"status": "success", "product": {"code": "0000000000000"}}), OFFUnavailable),
        (FakeResponse(200, json_error=True), OFFUnavailable),
        (FakeResponse(200, ["unexpected"]), OFFUnavailable),
    ],
)
def test_fetch_product_error_mapping(monkeypatch, response, expected):
    patch_off_client(monkeypatch, response=response)
    with pytest.raises(expected):
        fetch_product("7891234567890")


def test_fetch_product_network_error_and_timeout(monkeypatch):
    patch_off_client(monkeypatch, exc=httpx.ReadTimeout("timeout"))
    with pytest.raises(OFFUnavailable):
        fetch_product("7891234567890")
    patch_off_client(monkeypatch, exc=httpx.ConnectError("refused"))
    with pytest.raises(OFFUnavailable):
        fetch_product("7891234567890")


# ---------------------------------------------------------------------------
# OFF ingestion into catalog (feature-flag path)
# ---------------------------------------------------------------------------


def test_fetch_and_ingest_off_creates_product_and_links_category(monkeypatch, settings):
    settings.OFF_ENABLED = True
    Category.objects.create(slug="snacks", name="Snacks", off_tags=["en:snacks"])
    monkeypatch.setattr("integrations.openfoodfacts.client.fetch_product", lambda ean: RAW_OFF)
    product = fetch_and_ingest_off("7891234567890")
    assert product is not None
    assert product.name == "Biscoito Integral"
    assert product.brand == "Marca Boa"
    assert product.source_name == "Open Food Facts"
    assert product.additives.filter(code="INS 621").exists()
    assert set(product.categories.values_list("slug", flat=True)) == {"snacks"}
    assert product.allergens_present == ["milk", "gluten"]
    assert product.score.quality_score == 69  # 75 (B) - 4 (NOVA 3) - 2 (1 additive)
    assert product.image_urls[0] == "https://images.openfoodfacts.org/front.jpg"


def test_fetch_and_ingest_off_disabled_returns_none(settings):
    settings.OFF_ENABLED = False
    assert fetch_and_ingest_off("7891234567890") is None


def test_fetch_and_ingest_off_not_found_and_rate_limit(monkeypatch, settings):
    settings.OFF_ENABLED = True
    monkeypatch.setattr(
        "integrations.openfoodfacts.client.fetch_product",
        lambda ean: (_ for _ in ()).throw(OFFNotFound()),
    )
    assert fetch_and_ingest_off("7891234567890") is None

    calls = []
    monkeypatch.setattr(
        "integrations.openfoodfacts.client.fetch_product",
        lambda ean: (_ for _ in ()).throw(OFFRateLimited()),
    )
    monkeypatch.setattr("catalog.services.enqueue", lambda task, *args, **kwargs: calls.append((task, args)))
    assert fetch_and_ingest_off("7891234567891") is None
    assert len(calls) == 1
    calls.clear()
    assert fetch_and_ingest_off("7891234567891", enqueue_on_failure=False) is None
    assert calls == []


def test_barcode_scan_resolves_from_off_when_enabled(api, monkeypatch, settings):
    settings.OFF_ENABLED = True
    monkeypatch.setattr("integrations.openfoodfacts.client.fetch_product", lambda ean: RAW_OFF)
    response = api.get("/products/barcode/7891234567890/")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Biscoito Integral"
    assert body["quality"] == {"score": 69, "label": "good"}
    assert "for_you" not in body
    assert Product.objects.filter(barcode="7891234567890").count() == 1


# ---------------------------------------------------------------------------
# Firebase fake verifier + generic error handlers
# ---------------------------------------------------------------------------


def test_fake_firebase_verify_id_token():
    claims = verify_id_token(make_token("uid-1", email="a@b.com", name="Ana", provider="apple.com"))
    assert claims["uid"] == "uid-1"
    assert claims["email"] == "a@b.com"
    assert claims["name"] == "Ana"
    assert claims["firebase"]["sign_in_provider"] == "apple.com"


@pytest.mark.parametrize("token", ["", "not-fake", "fake:no-payload", "fake:uid:!!!", "fake:uid:" + "e30"])
def test_fake_firebase_verify_id_token_rejects_invalid(token):
    with pytest.raises(FirebaseTokenError):
        verify_id_token(token)


def test_unknown_route_and_method_not_allowed(api):
    not_found = api.get("/does-not-exist/")
    assert not_found.status_code == 404
    assert not_found.json()["code"] == "NOT_FOUND"

    method = api.post("/core/config/", {}, format="json")
    assert method.status_code == 405
    assert method.json()["code"] == "METHOD_NOT_ALLOWED"


def test_health_endpoint_ok(api):
    response = api.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
