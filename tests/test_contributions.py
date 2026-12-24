from urllib.parse import urlparse

import pytest

from catalog.models import Product
from contributions.models import (
    ProductCorrection,
    ProductRequest,
    Submission,
    SubmissionPhoto,
)
from ledger.services import get_balance
from notifications.models import Notification
from tests.helpers import client_for, make_product


@pytest.fixture
def product():
    return make_product(name="Arroz", brand="Marca", barcode="7891234567890")


def upload_ticket(auth_client, barcode, kind="front", content=b"fake-image-bytes"):
    response = auth_client.post(
        "/submissions/upload-url/",
        {"barcode": barcode, "photos": [{"kind": kind, "content_type": "image/png"}]},
        format="json",
    )
    assert response.status_code == 201, response.content
    ticket = response.json()["tickets"][0]
    path = urlparse(ticket["upload_url"]).path
    put_response = auth_client.put(path, data=content, content_type="image/png")
    assert put_response.status_code == 200, put_response.content
    return ticket


def make_submission(user, barcode, *, status="in_review", extracted=None):
    return Submission.objects.create(
        user=user,
        barcode=barcode,
        status=status,
        extracted_data=extracted or {"name": "Produto Teste", "brand": "Marca", "allergens": [], "traces": []},
    )


def test_requests_flow_and_idempotency(auth_client, user, make_user):
    first = auth_client.post("/requests/", {"barcode": "7890000000100"}, format="json")
    assert first.status_code == 201
    body = first.json()
    assert body["barcode"] == "7890000000100"
    assert body["status"] == "queued"
    assert body["demand_count"] == 1
    assert body["already_queued"] is False

    repeat = auth_client.post("/requests/", {"barcode": "7890000000100"}, format="json")
    assert repeat.status_code == 200
    assert repeat.json()["code"] == "already_queued"
    assert repeat.json()["detail"] == "A equipe já foi informada, em breve iremos adicionar o produto"
    assert repeat.json()["demand_count"] == 1

    other = make_user(name="Bia")
    other_client = client_for(other)
    second = other_client.post("/requests/", {"barcode": "7890000000100"}, format="json")
    assert second.status_code == 200
    assert second.json()["code"] == "already_queued"
    assert second.json()["demand_count"] == 2

    sub_delete = other_client.delete("/requests/7890000000100/subscribe/")
    assert sub_delete.status_code == 204
    assert ProductRequest.objects.get(barcode="7890000000100").demand_count == 1

    resubscribe = other_client.post("/requests/7890000000100/subscribe/")
    assert resubscribe.status_code == 201
    assert resubscribe.json()["demand_count"] == 2
    again = other_client.post("/requests/7890000000100/subscribe/")
    assert again.status_code == 200
    assert again.json()["created"] is False
    assert ProductRequest.objects.get(barcode="7890000000100").demand_count == 2


def test_request_for_existing_product_and_validation(auth_client, product):
    response = auth_client.post("/requests/", {"barcode": "7891234567890"}, format="json")
    assert response.status_code == 200
    assert response.json()["code"] == "PRODUCT_ALREADY_EXISTS"
    assert response.json()["product_id"] == str(product.id)

    bad = auth_client.post("/requests/", {"barcode": "123"}, format="json")
    assert bad.status_code == 400
    assert bad.json()["code"] == "VALIDATION_ERROR"

    missing = auth_client.post("/requests/7890000000777/subscribe/")
    assert missing.status_code == 404


def test_upload_url_validation_and_local_upload(auth_client, user):
    bad_barcode = auth_client.post("/submissions/upload-url/", {"barcode": "123", "photos": [{"kind": "front"}]}, format="json")
    assert bad_barcode.status_code == 400
    bad_kind = auth_client.post(
        "/submissions/upload-url/",
        {"barcode": "7890000000200", "photos": [{"kind": "back", "content_type": "image/png"}]},
        format="json",
    )
    assert bad_kind.status_code == 400
    empty = auth_client.post("/submissions/upload-url/", {"barcode": "7890000000200", "photos": []}, format="json")
    assert empty.status_code == 400

    response = auth_client.post(
        "/submissions/upload-url/",
        {"barcode": "7890000000200", "photos": [{"kind": "front", "content_type": "image/png"}, {"kind": "ingredients", "content_type": "image/png"}]},
        format="json",
    )
    assert response.status_code == 201
    tickets = response.json()["tickets"]
    assert len(tickets) == 2
    assert all(t["upload_url"].startswith("http://testserver/submissions/upload-local/") for t in tickets)

    path = urlparse(tickets[0]["upload_url"]).path
    assert auth_client.put(path, data=b"", content_type="image/png").status_code == 400
    assert auth_client.put(path, data=b"x" * 10, content_type="image/png").status_code == 200
    missing = auth_client.put("/submissions/upload-local/00000000-0000-0000-0000-000000000000/", data=b"x", content_type="image/png")
    assert missing.status_code == 404


def test_submission_flow_creates_in_review_submission(auth_client, user):
    ticket = upload_ticket(auth_client, "7890000000300")
    response = auth_client.post(
        "/submissions/",
        {"barcode": "7890000000300", "photos": [{"kind": "front", "object_key": ticket["object_key"]}]},
        format="json",
    )
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["status"] == "in_review"
    assert body["barcode"] == "7890000000300"
    assert body["extracted_data"]["name"] == "Produto Submetido"
    assert body["photos"][0]["kind"] == "front"
    assert body["extraction"]["provider"] == "fake"
    assert body["extraction"]["status"] == "completed"
    submission = Submission.objects.get(pk=body["id"])
    assert SubmissionPhoto.objects.filter(submission=submission).count() == 1
    assert Product.objects.filter(barcode="7890000000300").count() == 0

    listed = auth_client.get("/submissions/?status=in_review")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    invalid_status = auth_client.get("/submissions/?status=whatever")
    assert invalid_status.status_code == 400

    # Same ticket cannot be consumed again
    reuse = auth_client.post(
        "/submissions/",
        {"barcode": "7890000000300", "photos": [{"kind": "front", "object_key": ticket["object_key"]}]},
        format="json",
    )
    assert reuse.status_code == 400


def test_submission_requires_uploaded_front_photo(auth_client):
    no_photos = auth_client.post("/submissions/", {"barcode": "7890000000301", "photos": []}, format="json")
    assert no_photos.status_code == 400

    response = auth_client.post(
        "/submissions/upload-url/",
        {"barcode": "7890000000302", "photos": [{"kind": "front", "content_type": "image/png"}]},
        format="json",
    )
    ticket = response.json()["tickets"][0]
    not_uploaded = auth_client.post(
        "/submissions/",
        {"barcode": "7890000000302", "photos": [{"kind": "front", "object_key": ticket["object_key"]}]},
        format="json",
    )
    assert not_uploaded.status_code == 400

    ingredients_only_ticket = upload_ticket(auth_client, "7890000000303", kind="ingredients")
    no_front = auth_client.post(
        "/submissions/",
        {"barcode": "7890000000303", "photos": [{"kind": "ingredients", "object_key": ingredients_only_ticket["object_key"]}]},
        format="json",
    )
    assert no_front.status_code == 400
    assert "front" in str(no_front.json()["errors"])


def test_submission_for_existing_product_conflicts(auth_client, product):
    ticket = upload_ticket(auth_client, product.barcode)
    response = auth_client.post(
        "/submissions/",
        {"barcode": product.barcode, "photos": [{"kind": "front", "object_key": ticket["object_key"]}]},
        format="json",
    )
    assert response.status_code == 409
    assert response.json()["code"] == "CONFLICT"


def test_review_requires_reviewer_level_and_not_own_submission(user, make_user, client_factory):
    submission = make_submission(user, "7890000000400")
    novice = client_for(user)
    assert novice.get("/gamification/review/queue/").status_code == 403
    assert novice.get("/gamification/review/queue/").json()["code"] == "LEVEL_REQUIRED"

    reviewer = make_user(name="Revisor", points=600)
    reviewer_client = client_for(reviewer)
    queue = reviewer_client.get("/gamification/review/queue/")
    assert queue.status_code == 200
    assert queue.json()["count"] == 1
    assert queue.json()["results"][0]["id"] == str(submission.id)

    own = make_submission(reviewer, "7890000000401")
    own_queue = reviewer_client.get("/gamification/review/queue/").json()
    assert all(item["id"] != str(own.id) for item in own_queue["results"])
    own_review = reviewer_client.post(f"/gamification/review/{own.id}/", {"decision": "confirm"}, format="json")
    assert own_review.status_code == 403
    assert own_review.json()["code"] == "FORBIDDEN"


def test_review_confirm_publishes_product_awards_points_and_notifies(user, make_user, client_factory):
    # Submitter asks for the product (so they become a subscriber) and submits it
    submitter_client = client_for(user)
    submitter_client.post("/requests/", {"barcode": "7890000000500"}, format="json")
    submission = make_submission(user, "7890000000500")

    reviewer = make_user(name="Revisor", points=600)
    reviewer_client = client_for(reviewer)
    response = reviewer_client.post(f"/gamification/review/{submission.id}/", {"decision": "confirm"}, format="json")
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["status"] == "approved"
    assert body["product_id"]

    product = Product.objects.get(pk=body["product_id"])
    assert product.name == "Produto Teste"
    assert product.source_name == "Kume"
    assert product.score.quality_label == "unknown"

    user.refresh_from_db()
    assert get_balance(user) == 100
    assert get_balance(reviewer) == 620  # 600 seed + 20 review

    request_obj = ProductRequest.objects.get(barcode="7890000000500")
    assert request_obj.status == ProductRequest.STATUS_FULFILLED
    assert request_obj.fulfilled_product_id == product.id
    assert request_obj.subscriptions.get().notified_at is not None
    assert Notification.objects.filter(user=user, type="product_available").exists()
    assert Notification.objects.filter(user=user, type="submission_approved").exists()

    # Idempotent: deciding again is a conflict, points are not duplicated
    again = reviewer_client.post(f"/gamification/review/{submission.id}/", {"decision": "confirm"}, format="json")
    assert again.status_code == 409
    assert get_balance(user) == 100
    assert reviewer.get_balance() if hasattr(reviewer, "get_balance") else True

    ledger = submitter_client.get("/ledger/history/").json()
    assert ledger["total_points"] == 100
    assert ledger["count"] == 1
    assert ledger["results"][0]["source"] == "submission_approved"

    # Product now resolves by barcode with full personalized payload
    scan = submitter_client.get("/products/barcode/7890000000500/")
    assert scan.status_code == 200
    assert scan.json()["for_you"]["percent"] == 100


def test_review_reject_notifies_and_does_not_publish(user, make_user, client_factory):
    submission = make_submission(user, "7890000000600")
    reviewer = make_user(points=600)
    reviewer_client = client_for(reviewer)
    response = reviewer_client.post(f"/gamification/review/{submission.id}/", {"decision": "reject", "note": "Foto ilegível"}, format="json")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "rejected"
    assert body["rejection_reason"] == "Foto ilegível"
    assert not Product.objects.filter(barcode="7890000000600").exists()
    assert get_balance(user) == 0
    assert Notification.objects.filter(user=user, type="submission_rejected").exists()

    # Admin cannot approve a rejected submission
    staff = make_user(name="Staff", is_staff=True)
    approve = client_for(staff).post(f"/admin/submissions/{submission.id}/approve/", {}, format="json")
    assert approve.status_code == 409
    assert approve.json()["code"] == "CONFLICT"


def test_allergen_submission_escalates_and_requires_staff(user, make_user, client_factory, monkeypatch):
    def fake_extract(barcode, photos=None):
        return {
            "data": {
                "name": "Biscoito com Leite",
                "brand": "Marca",
                "ingredients_text": "leite",
                "allergens": ["milk"],
                "traces": [],
                "nutrition": {"proteins_100g": 8},
                "attributes": {"nutriscore_grade": "c", "nova_group": 3},
            },
            "confidence": {"name": 0.95, "allergens": 0.95},
            "raw": {"provider": "fake"},
            "provider": "fake",
            "model": "fake-v1",
        }

    monkeypatch.setattr("integrations.ai.extractor.extract_product", fake_extract)
    submitter_client = client_for(user)
    ticket = upload_ticket(submitter_client, "7890000000700")
    created = submitter_client.post(
        "/submissions/",
        {"barcode": "7890000000700", "photos": [{"kind": "front", "object_key": ticket["object_key"]}]},
        format="json",
    )
    assert created.status_code == 201
    submission_id = created.json()["id"]
    assert created.json()["status"] == "escalated"
    assert Submission.objects.filter(pk=submission_id, status="escalated").exists()

    reviewer = make_user(name="Revisor", points=600)
    reviewer_client = client_for(reviewer)
    queue = reviewer_client.get("/gamification/review/queue/").json()
    assert all(item["id"] != submission_id for item in queue["results"])

    blocked = reviewer_client.post(f"/gamification/review/{submission_id}/", {"decision": "confirm"}, format="json")
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "LEVEL_REQUIRED"
    assert not Product.objects.filter(barcode="7890000000700").exists()

    staff = make_user(name="Staff", is_staff=True)
    approved = client_for(staff).post(f"/admin/submissions/{submission_id}/approve/", {}, format="json")
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    product = Product.objects.get(barcode="7890000000700")
    assert product.allergens_present == ["milk"]


def test_reviewer_correction_touching_allergens_escalates(user, make_user, client_factory):
    submission = make_submission(user, "7890000000800")
    reviewer = make_user(points=600)
    reviewer_client = client_for(reviewer)
    response = reviewer_client.post(
        f"/gamification/review/{submission.id}/",
        {"decision": "correct", "corrections": {"allergens": ["milk"]}, "note": "Tem leite"},
        format="json",
    )
    assert response.status_code == 200
    assert response.json()["status"] == "escalated"
    assert not Product.objects.filter(barcode="7890000000800").exists()
    submission.refresh_from_db()
    assert submission.extracted_data["allergens"] == ["milk"]

    staff = make_user(is_staff=True)
    approved = client_for(staff).post(f"/admin/submissions/{submission.id}/approve/", {}, format="json")
    assert approved.status_code == 200
    assert Product.objects.get(barcode="7890000000800").allergens_present == ["milk"]


def test_reviewer_correction_without_allergens_publishes(user, make_user, client_factory):
    submission = make_submission(user, "7890000000810", extracted={"name": "Nome Errado", "brand": "Marca"})
    reviewer = make_user(points=600)
    response = client_for(reviewer).post(
        f"/gamification/review/{submission.id}/",
        {"decision": "correct", "corrections": {"name": "Nome Correto"}},
        format="json",
    )
    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert Product.objects.get(barcode="7890000000810").name == "Nome Correto"


def test_reviewer_confirm_requires_decision_and_staff_can_review_escalated(user, make_user, client_factory):
    submission = make_submission(user, "7890000000820", status="in_review")
    reviewer = make_user(points=600)
    invalid = client_for(reviewer).post(f"/gamification/review/{submission.id}/", {"decision": "maybe"}, format="json")
    assert invalid.status_code == 400
    missing = client_for(reviewer).post(f"/gamification/review/{submission.id}/", {"decision": "correct"}, format="json")
    assert missing.status_code == 400

    # Staff at normal level cannot call the reviewer endpoint (needs level Revisor)
    staff = make_user(is_staff=True)
    response = client_for(staff).post(f"/gamification/review/{submission.id}/", {"decision": "confirm"}, format="json")
    assert response.status_code == 403
    assert response.json()["code"] == "LEVEL_REQUIRED"


def test_corrections_require_collaborator_level(user, make_user, client_factory, product):
    novice = client_for(user)
    body = {"product_id": str(product.id), "fields": {"name": "Corrigido"}}
    denied = novice.post("/submissions/corrections/", body, format="json")
    assert denied.status_code == 403
    assert denied.json()["code"] == "LEVEL_REQUIRED"

    collaborator = make_user(points=150)
    response = client_for(collaborator).post("/submissions/corrections/", body, format="json")
    assert response.status_code == 201
    assert response.json()["status"] == "pending"
    assert ProductCorrection.objects.filter(user=collaborator).count() == 1

    bad = client_for(collaborator).post("/submissions/corrections/", {"product_id": str(product.id)}, format="json")
    assert bad.status_code == 400
    missing = client_for(collaborator).post(
        "/submissions/corrections/",
        {"product_id": "00000000-0000-0000-0000-000000000000", "fields": {"name": "X"}},
        format="json",
    )
    assert missing.status_code == 404


def test_submission_extraction_failure_escalates(user, monkeypatch):
    from contributions.services import run_extraction

    monkeypatch.setattr("integrations.ai.extractor.extract_product", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    submission = Submission.objects.create(user=user, barcode="7890000000900", status=Submission.STATUS_PROCESSING)
    run_extraction(submission.id)
    submission.refresh_from_db()
    assert submission.status == Submission.STATUS_ESCALATED
    assert submission.extraction.status == "failed"
    assert "boom" in submission.extraction.error
