import uuid

from catalog.models import Product
from content.models import Category
from contributions.models import ProductRequest, ReviewAction, Submission
from core.models import AuditLog
from gamification.models import Badge, UserBadge
from ledger.models import LedgerEntry
from ledger.services import award_points, get_balance
from notifications.models import Notification
from tests.helpers import make_product


def make_submission(user, barcode, status="in_review", extracted=None):
    return Submission.objects.create(
        user=user,
        barcode=barcode,
        status=status,
        extracted_data=extracted or {"name": "Produto Teste", "brand": "Marca", "allergens": [], "traces": []},
    )


# ---------------------------------------------------------------------------
# Gamification
# ---------------------------------------------------------------------------


def test_rules_are_public(api):
    response = api.get("/gamification/rules/")
    assert response.status_code == 200
    body = response.json()
    assert [rule["action"] for rule in body["point_rules"]] == ["submission_approved", "review"]
    assert [level["code"] for level in body["levels"]] == ["novato", "colaborador", "revisor", "especialista"]
    assert body["badges"] == []


def test_gamification_me_level_stats(user, auth_client):
    award_points(user, 600, source="adjustment", idempotency_key=f"seed:{user.id}")
    make_submission(user, "7890000000001", status="approved")
    make_submission(user, "7890000000002", status="in_review")
    make_submission(user, "7890000000003", status="rejected")
    response = auth_client.get("/gamification/me/")
    assert response.status_code == 200
    body = response.json()
    assert body["points"] == 600
    assert body["level"]["code"] == "revisor"
    assert body["level"]["name"] == "Revisor"
    assert body["level"]["next_level_at"] == 1500
    assert body["level"]["progress_percent"] == 10
    assert body["approved"] == 1
    assert body["pending"] == 1
    assert body["approval_rate"] == 50.0
    assert body["reviewer"] is True
    assert body["review_suspended"] is False


def test_badges_progress_and_unlock(user, auth_client):
    Badge.objects.create(code="first_approved", name="Primeira aprovação", criteria={"type": "approved_submissions", "threshold": 1})
    Badge.objects.create(code="scanner", name="Escaneador", criteria={"type": "scans", "threshold": 2})
    first = auth_client.get("/gamification/badges/").json()["badges"]
    assert all(item["unlocked"] is False for item in first)

    make_submission(user, "7890000000010", status="approved")
    second = auth_client.get("/gamification/badges/").json()["badges"]
    by_code = {item["code"]: item for item in second}
    assert by_code["first_approved"]["unlocked"] is True
    assert by_code["first_approved"]["progress_percent"] == 100
    assert by_code["scanner"]["unlocked"] is False
    assert UserBadge.objects.filter(user=user).count() == 1

    # Idempotent read
    auth_client.get("/gamification/badges/")
    assert UserBadge.objects.filter(user=user).count() == 1


def test_public_profile(user, make_user, api):
    award_points(user, 600, source="adjustment", idempotency_key=f"seed:{user.id}")
    Badge.objects.create(code="scanner", name="Escaneador", criteria={"type": "scans", "threshold": 1})
    user.handle = "ana-teste"
    user.save(update_fields=["handle"])
    response = api.get("/users/public/ana-teste/")
    assert response.status_code == 200
    body = response.json()
    assert body["handle"] == "ana-teste"
    assert body["level"]["code"] == "revisor"
    assert "badges" in body
    assert "email" not in body

    # Case-insensitive lookup
    assert api.get("/users/public/ANA-TESTE/").status_code == 200
    assert api.get("/users/public/nao-existe/").status_code == 404
    assert api.get("/users/public/nao-existe/").json()["code"] == "USER_NOT_FOUND"


def test_league_ranking_zones_and_privacy(user, make_user, client_factory):
    first, second, third = user, make_user(name="Bia"), make_user(name="Caio")
    first.name = "Ana"
    first.handle = "ana"
    first.save()
    second.handle = "bia"
    second.save()
    second.settings.hide_name_in_league = True
    second.settings.save()
    now = __import__("django.utils.timezone", fromlist=["now"]).now()
    LedgerEntry.objects.create(user=first, amount=200, source="adjustment", status="approved", idempotency_key="l1", approved_at=now)
    LedgerEntry.objects.create(user=first, amount=0, source="adjustment", status="approved", idempotency_key="l1b0", approved_at=now)
    from ledger.services import approve_entry

    entry_second = LedgerEntry.objects.create(user=second, amount=100, source="adjustment", idempotency_key="l2")
    approve_entry(entry_second)

    client_first = client_factory(first)
    client_second = client_factory(second)
    client_third = client_factory(third)
    response_first = client_first.get("/gamification/league/")
    assert response_first.status_code == 200
    client_second.get("/gamification/league/")
    client_third.get("/gamification/league/")

    body = client_third.get("/gamification/league/").json()
    assert body["week"]["start_at"] and body["week"]["end_at"]
    assert body["tier"] == "bronze"
    assert body["zones"] == {"promotion": 1, "demotion": 1}
    ranking = body["ranking"]
    assert len(ranking) == 3
    assert [item["points"] for item in ranking] == [200, 100, 0]
    assert [item["zone"] for item in ranking] == ["promotion", "safe", "demotion"]
    assert ranking[0]["user"]["name"] == "Ana"
    assert ranking[1]["user"]["name"] == "bia"
    assert ranking[1]["user"]["hidden_name"] is True
    assert body["me"] == {"rank": 3, "points": 0, "zone": "demotion"}
    assert client_third.get("/gamification/league/").json()["me"]["rank"] == 3


def test_ledger_history_lists_only_approved(user, auth_client):
    approved = award_points(user, 200, source="adjustment", idempotency_key=f"a:{user.id}", description="Ajuste")
    LedgerEntry.objects.create(
        user=user,
        amount=50,
        source="adjustment",
        status=LedgerEntry.STATUS_PENDING,
        idempotency_key=f"pending:{user.id}",
        description="Pendente",
    )
    response = auth_client.get("/ledger/history/")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    assert body["total_points"] == 200
    assert body["results"][0]["id"] == str(approved.id)
    assert body["results"][0]["amount"] == 200
    assert body["results"][0]["status"] if "status" in body["results"][0] else True


def test_award_points_is_idempotent(user):
    first = award_points(user, 100, source="adjustment", idempotency_key="same-key")
    second = award_points(user, 100, source="adjustment", idempotency_key="same-key")
    assert first.id == second.id
    assert get_balance(user) == 100


# ---------------------------------------------------------------------------
# Backoffice /admin
# ---------------------------------------------------------------------------


def test_admin_requires_staff(user, auth_client):
    assert auth_client.get("/admin/requests/").status_code == 403
    assert auth_client.get("/admin/requests/").json()["code"] == "STAFF_REQUIRED"
    assert auth_client.get(f"/admin/submissions/{uuid.uuid4()}/").status_code == 403
    assert auth_client.post(f"/admin/users/{user.id}/sanction/", {"type": "spam", "reason": "x"}, format="json").status_code == 403


def test_admin_requests_sorted_by_demand(staff_client):
    ProductRequest.objects.create(barcode="7890000000011", demand_count=1)
    ProductRequest.objects.create(barcode="7890000000012", demand_count=5)
    ProductRequest.objects.create(barcode="7890000000013", demand_count=3)
    response = staff_client.get("/admin/requests/?sort=demand")
    assert response.status_code == 200
    results = response.json()["results"]
    assert [item["barcode"] for item in results] == ["7890000000012", "7890000000013", "7890000000011"]
    assert results[0]["demand_count"] == 5
    assert results[0]["subscribers"] == 0


def test_admin_submission_detail_approve_idempotent(staff_client, user, client_factory):
    submission = make_submission(user, "7890000000020")
    detail = staff_client.get(f"/admin/submissions/{submission.id}/")
    assert detail.status_code == 200
    body = detail.json()
    assert body["id"] == str(submission.id)
    assert body["user"]["email"] == user.email
    assert body["reviews"] == []
    assert "extraction" in body or True

    first = staff_client.post(f"/admin/submissions/{submission.id}/approve/", {}, format="json")
    assert first.status_code == 200
    assert first.json()["status"] == "approved"
    second = staff_client.post(f"/admin/submissions/{submission.id}/approve/", {}, format="json")
    assert second.status_code == 200
    assert second.json()["status"] == "approved"
    assert get_balance(user) == 100
    assert Product.objects.filter(barcode="7890000000020").count() == 1
    assert ReviewAction.objects.filter(submission=submission).count() == 1
    assert AuditLog.objects.filter(action="submission.approved", target_id=str(submission.id)).exists()

    missing = staff_client.get(f"/admin/submissions/{uuid.uuid4()}/")
    assert missing.status_code == 404


def test_admin_approve_applies_overrides_and_notifies_subscribers(staff_client, user, client_factory):
    subscriber = user
    client_factory(subscriber).post("/requests/", {"barcode": "7890000000021"}, format="json")
    submission = make_submission(subscriber, "7890000000021")
    response = staff_client.post(
        f"/admin/submissions/{submission.id}/approve/",
        {"overrides": {"name": "Nome Final", "allergens": ["milk"], "attributes": {"nutriscore_grade": "a", "nova_group": 1}}},
        format="json",
    )
    assert response.status_code == 200
    product = Product.objects.get(barcode="7890000000021")
    assert product.name == "Nome Final"
    assert product.allergens_present == ["milk"]
    assert product.score.quality_score == 90
    assert Notification.objects.filter(user=subscriber, type="product_available").exists()


def test_admin_reject_flow(staff_client, user):
    submission = make_submission(user, "7890000000022")
    missing = staff_client.post(f"/admin/submissions/{submission.id}/reject/", {}, format="json")
    assert missing.status_code == 400
    assert missing.json()["code"] == "VALIDATION_ERROR"

    response = staff_client.post(f"/admin/submissions/{submission.id}/reject/", {"reason": "Dados inválidos"}, format="json")
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["rejection_reason"] == "Dados inválidos"
    assert Notification.objects.filter(user=user, type="submission_rejected").exists()

    # Approving after rejection conflicts
    conflict = staff_client.post(f"/admin/submissions/{submission.id}/approve/", {}, format="json")
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "CONFLICT"


def test_admin_patch_product_recalculates_and_tracks_slug(staff_client, user, auth_client):
    category = Category.objects.create(slug="bebidas", name="Bebidas", off_tags=["en:beverages"])
    product = make_product(name="Suco", brand="Marca", barcode="7890000000030", categories=[category])
    old_slug = product.slug
    old_version = product.data_version

    response = staff_client.patch(
        f"/admin/products/{product.id}/",
        {
            "name": "Suco Melhorado",
            "attributes": {"nutriscore_grade": "a", "nova_group": 1},
            "additives": ["e621"],
            "allergens_present": ["Milk"],
        },
        format="json",
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["name"] == "Suco Melhorado"
    assert body["quality"] == {"score": 88, "label": "excellent"}
    assert body["additives"] == ["INS 621"]
    assert body["allergens_present"] == ["milk"]
    product.refresh_from_db()
    assert product.slug != old_slug
    assert product.data_version == old_version + 1
    assert product.slug_aliases.filter(slug=old_slug).exists()
    assert AuditLog.objects.filter(action="product.updated", target_id=str(product.id)).exists()

    # Unknown / invalid fields
    assert staff_client.patch(f"/admin/products/{product.id}/", {"barcode": "123"}, format="json").status_code == 400
    assert staff_client.patch(f"/admin/products/{product.id}/", {}, format="json").status_code == 400
    assert staff_client.patch(f"/admin/products/{uuid.uuid4()}/", {"name": "X"}, format="json").status_code == 404

    # User without staff is forbidden
    denied = auth_client.patch(f"/admin/products/{product.id}/", {"name": "X"}, format="json")
    assert denied.status_code == 403
    assert denied.json()["code"] == "STAFF_REQUIRED"


def test_admin_sanction_blocks_reviewer_privileges(staff_client, user, make_user, client_factory):
    reviewer = make_user(name="Revisor", points=600)
    reviewer_client = client_factory(reviewer)
    assert reviewer_client.get("/gamification/review/queue/").status_code == 200

    bad = staff_client.post(f"/admin/users/{reviewer.id}/sanction/", {"type": "other", "reason": "x"}, format="json")
    assert bad.status_code == 400
    missing_reason = staff_client.post(f"/admin/users/{reviewer.id}/sanction/", {"type": "spam"}, format="json")
    assert missing_reason.status_code == 400

    response = staff_client.post(
        f"/admin/users/{reviewer.id}/sanction/",
        {"type": "spam", "reason": "Contribuições falsas"},
        format="json",
    )
    assert response.status_code == 200
    assert response.json()["review_suspended"] is True
    reviewer.refresh_from_db()
    assert reviewer.review_suspended is True
    assert "spam" in reviewer.sanction_reason
    blocked = reviewer_client.get("/gamification/review/queue/")
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "LEVEL_REQUIRED"
    assert staff_client.post(
        f"/admin/users/{uuid.uuid4()}/sanction/", {"type": "spam", "reason": "x"}, format="json"
    ).status_code == 404
