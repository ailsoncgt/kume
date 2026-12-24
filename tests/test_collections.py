import pytest

from library.models import ScanHistoryItem
from tests.helpers import make_product


@pytest.fixture
def product():
    return make_product(name="Arroz", barcode="7891234567890")


def test_public_history_is_404(api):
    assert api.get("/history/").status_code == 401


def test_history_batch_idempotency_and_errors(auth_client, user, product):
    payload = {
        "items": [
            {"barcode": "7891234567890", "source": "offline", "scanned_at": "2026-12-20T10:00:00Z", "client_scan_id": "11111111-1111-1111-1111-111111111111"},
            {"barcode": "7890000000000", "source": "offline", "scanned_at": "2026-12-20T11:00:00Z"},
            {"barcode": "123", "source": "offline", "scanned_at": "2026-12-20T11:00:00Z"},
        ]
    }
    response = auth_client.post("/history/", payload, format="json")
    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] == 2
    assert body["duplicates"] == 0
    assert len(body["errors"]) == 1
    assert body["errors"][0]["index"] == 2

    assert ScanHistoryItem.objects.filter(user=user).count() == 2
    linked = ScanHistoryItem.objects.get(barcode="7891234567890")
    assert linked.product_id == product.id
    unlinked = ScanHistoryItem.objects.get(barcode="7890000000000")
    assert unlinked.product_id is None

    # Replay: client_scan_id dedupes the first; second item hits (user, barcode, scanned_at)
    replay = auth_client.post("/history/", payload, format="json")
    assert replay.json()["accepted"] == 0
    assert replay.json()["duplicates"] == 2
    assert ScanHistoryItem.objects.filter(user=user).count() == 2


def test_history_list_links_late_product_and_has_for_you(auth_client, user):
    response = auth_client.post(
        "/history/",
        {"items": [{"barcode": "7891234567899", "scanned_at": "2026-12-20T10:00:00Z"}]},
        format="json",
    )
    assert response.json()["accepted"] == 1
    item = ScanHistoryItem.objects.get(user=user)
    assert item.product is None

    listed = auth_client.get("/history/").json()
    assert listed["count"] == 1
    assert listed["results"][0]["product"] is None

    # New scan of the same barcode after the catalog has it links the product
    product = make_product(name="Novo", barcode="7891234567899")
    auth_client.get("/products/barcode/7891234567899/")
    item.refresh_from_db()
    assert item.product_id == product.id
    listed = auth_client.get("/history/").json()
    assert listed["results"][0]["product"]["for_you"]["percent"] == 100


def test_history_delete_item_and_clear(auth_client, user, product):
    auth_client.post("/history/", {"items": [{"barcode": "7891234567890", "scanned_at": "2026-12-20T10:00:00Z"}]}, format="json")
    item = ScanHistoryItem.objects.get(user=user)
    assert auth_client.delete(f"/history/{item.id}/").status_code == 204
    assert not ScanHistoryItem.objects.filter(user=user).exists()

    auth_client.get("/products/barcode/7891234567890/")
    auth_client.get("/products/barcode/7891234567890/")
    assert ScanHistoryItem.objects.filter(user=user).count() == 2
    assert auth_client.delete("/history/").status_code == 204
    assert ScanHistoryItem.objects.filter(user=user).count() == 0
    assert auth_client.delete(f"/history/{item.id}/").status_code == 404


def test_favorites_are_idempotent(auth_client, user, product):
    first = auth_client.post("/favorites/", {"product_id": str(product.id)}, format="json")
    assert first.status_code == 201
    assert first.json()["product"]["id"] == str(product.id)
    assert first.json()["product"]["for_you"]["percent"] == 100

    second = auth_client.post("/favorites/", {"product_id": str(product.id)}, format="json")
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]

    listed = auth_client.get("/favorites/").json()
    assert listed["count"] == 1
    assert listed["results"][0]["product"]["quality"]["score"] == 56

    assert auth_client.delete(f"/favorites/{product.id}/").status_code == 204
    assert auth_client.delete(f"/favorites/{product.id}/").status_code == 204
    assert auth_client.get("/favorites/").json()["count"] == 0


def test_favorite_unknown_product_404(auth_client):
    import uuid

    response = auth_client.post("/favorites/", {"product_id": str(uuid.uuid4())}, format="json")
    assert response.status_code == 404
    assert response.json()["code"] == "PRODUCT_NOT_FOUND"
    assert auth_client.post("/favorites/", {}, format="json").status_code == 400


def test_shopping_list_crud(auth_client, product):
    created = auth_client.post("/shopping-list/", {"product_id": str(product.id), "quantity": "2"}, format="json")
    assert created.status_code == 201
    item_id = created.json()["id"]
    assert created.json()["product"]["name"] == "Arroz"
    assert created.json()["quantity"] == "2"

    custom = auth_client.post("/shopping-list/", {"custom_name": "Pão integral"}, format="json")
    assert custom.status_code == 201
    assert custom.json()["product"] is None
    assert custom.json()["custom_name"] == "Pão integral"

    assert auth_client.post("/shopping-list/", {}, format="json").status_code == 400

    listed = auth_client.get("/shopping-list/").json()
    assert listed["count"] == 2

    assert auth_client.delete(f"/shopping-list/{item_id}/").status_code == 204
    assert auth_client.get("/shopping-list/").json()["count"] == 1
    assert auth_client.delete(f"/shopping-list/{item_id}/").status_code == 404


def test_items_are_scoped_to_owner(user, make_user, client_factory, product):
    other = make_user(name="Bia")
    auth_client = client_factory(user)
    other_client = client_factory(other)
    created = auth_client.post("/shopping-list/", {"product_id": str(product.id)}, format="json").json()
    assert other_client.delete(f"/shopping-list/{created['id']}/").status_code == 404
    auth_client.post("/favorites/", {"product_id": str(product.id)}, format="json")
    assert other_client.get("/favorites/").json()["count"] == 0
