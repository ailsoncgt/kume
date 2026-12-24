import pytest

from content.models import AppConfig, Category, MethodologyVersion
from profiles.models import ProfileIdentity


def test_health(api):
    response = api.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["checks"] == {"database": "ok", "cache": "ok"}


def test_config_default_and_custom(api):
    response = api.get("/core/config/")
    assert response.status_code == 200
    assert response.json()["min_app_version"] == {"ios": "", "android": ""}
    assert response.json()["flags"] == {}

    AppConfig.objects.create(
        key="default",
        min_app_version_ios="1.0.0",
        min_app_version_android="1.0.1",
        flags={"premium_enabled": True},
        texts={"welcome": "Olá"},
    )
    response = api.get("/core/config/")
    body = response.json()
    assert body["min_app_version"] == {"ios": "1.0.0", "android": "1.0.1"}
    assert body["flags"] == {"premium_enabled": True}
    assert body["texts"] == {"welcome": "Olá"}


@pytest.mark.django_db
def test_onboarding_questions_are_versioned_catalog(api):
    response = api.get("/core/onboarding/questions/")
    assert response.status_code == 200
    body = response.json()
    assert body["version"] == "perfis-v1"
    questions = body["questions"]
    assert [q["id"] for q in questions] == ["goals", "behavior", "priorities", "restrictions", "context"]
    assert [q["code"] for q in questions] == ["goals", "behavior", "priorities", "restrictions", "context"]
    assert [q["order"] for q in questions] == [1, 2, 3, 4, 5]
    assert [q["type"] for q in questions] == ["multiple", "single", "multiple", "restrictions", "single"]
    assert questions[0]["text"] == "O que você quer melhorar?"
    assert [o["id"] for o in questions[0]["options"]] == [
        "lose_weight",
        "muscle_gain",
        "blood_pressure",
        "diabetes",
        "find_fast",
        "less_ultra_processed",
        "new_habits",
    ]
    restrictions = questions[3]
    assert [g["id"] for g in restrictions["groups"]] == ["allergies", "intolerances", "preferences"]
    assert restrictions["none_option"] == {"id": "none", "label": "Não tenho restrições"}
    assert [o["id"] for o in restrictions["groups"][1]["options"]] == [
        "gluten",
        "lactose",
        "sulphites",
        "histamine",
        "caffeine",
        "fodmap",
    ]

    english = api.get("/core/onboarding/questions/?language=en").json()
    assert english["version"] == "perfis-v1"
    assert english["questions"][0]["text"] == "What do you want to improve?"
    assert english["questions"][3]["none_option"]["label"] == "I have no restrictions"


@pytest.mark.django_db
def test_profile_preview_is_stateless_and_returns_full_contract(api):
    answers = {
        "goals": ["muscle_gain"],
        "behavior": "ingredients",
        "priorities": ["protein", "additives"],
        "restrictions": {"allergies": ["milk"], "intolerances": ["gluten"], "preferences": []},
        "context": "just_me",
    }
    response = api.post("/core/onboarding/profile-preview/", {"answers": answers}, format="json")
    assert response.status_code == 200
    body = response.json()
    assert body["version"] == "perfis-v1"
    assert body["status"] == "complete"
    assert body["primary"] == "performance"
    assert body["primary_source"] == "calculated"
    assert body["calculated_primary"] == "performance"
    assert body["secondary"] == "investigator"
    assert len(body["composition"]) == 6
    assert sum(item["percent"] for item in body["composition"]) == 100
    assert body["show_composition"] is True
    assert body["confidence"] == {
        "answered": 5,
        "total": 5,
        "label": "Análise baseada em 5 de 5 respostas · Perfis v1",
    }
    assert body["plan"]
    assert body["share"]["name"] == "O Performance"
    assert body["share"]["secondary"] == "O Investigador"
    assert body["share"]["mascot"] == "performance"
    assert ProfileIdentity.objects.count() == 0
    assert __import__("accounts.models", fromlist=["User"]).User.objects.count() == 0


def test_profile_preview_language_english(api):
    body = {
        "answers": {"goals": ["less_ultra_processed"], "context": "family_kids"},
        "language": "en",
    }
    response = api.post("/core/onboarding/profile-preview/", body, format="json")
    assert response.status_code == 200
    data = response.json()
    assert data["primary"] == "protector"
    assert "Profiles v1" in data["confidence"]["label"]
    assert "family" in data["message"].lower()
    assert data["share"]["name"] == "The Protector"

    header = api.post(
        "/core/onboarding/profile-preview/",
        {"answers": {"goals": ["less_ultra_processed"], "context": "family_kids"}},
        format="json",
        HTTP_ACCEPT_LANGUAGE="en-US,en;q=0.9",
    )
    assert header.status_code == 200
    assert header.json()["share"]["name"] == "The Protector"


def test_profile_preview_validates_answers(api):
    response = api.post("/core/onboarding/profile-preview/", {"answers": "bad"}, format="json")
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_ANSWER"

    response = api.post(
        "/core/onboarding/profile-preview/", {"answers": {"goals": ["unknown"]}}, format="json"
    )
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_ANSWER"
    assert "goals" in response.json()["errors"]

    response = api.post(
        "/core/onboarding/profile-preview/",
        {"answers": {"context": "family_kids"}, "chosen_profile": "nope"},
        format="json",
    )
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_ANSWER"
    assert "chosen_profile" in response.json()["errors"]

    missing = api.post("/core/onboarding/profile-preview/", {"chosen_profile": None}, format="json")
    assert missing.status_code == 400
    assert missing.json()["code"] == "INVALID_ANSWER"
    assert "answers" in missing.json()["errors"]


def test_categories_tree(api):
    parent = Category.objects.create(slug="laticinios", name="Laticínios", order=1)
    child = Category.objects.create(slug="leitotes", name="Leites", parent=parent, order=1)
    Category.objects.create(slug="inativa", name="Inativa", is_active=False)
    response = api.get("/core/categories/")
    assert response.status_code == 200
    tree = response.json()["categories"]
    assert len(tree) == 1
    assert tree[0]["id"] == str(parent.id)
    assert tree[0]["slug"] == "laticinios"
    assert tree[0]["children"][0]["id"] == str(child.id)


@pytest.mark.django_db
def test_categories_localized_names(api):
    parent = Category.objects.create(
        slug="biscuits-snacks",
        name="Biscuits & Snacks",
        translations={"en": "Biscuits & Snacks", "pt-BR": "Biscoitos e snacks"},
        order=1,
    )
    child = Category.objects.create(
        slug="biscuits",
        name="Biscuits",
        translations={"pt-BR": "Biscoitos"},
        parent=parent,
        order=1,
    )
    fallback = Category.objects.create(slug="fallback", name="Fallback", order=2)

    default_tree = api.get("/core/categories/").json()["categories"]
    assert default_tree[0]["name"] == "Biscoitos e snacks"
    assert default_tree[0]["children"][0]["name"] == "Biscoitos"
    assert default_tree[1]["name"] == "Fallback"

    english_tree = api.get("/core/categories/?language=en").json()["categories"]
    assert english_tree[0]["name"] == "Biscuits & Snacks"
    assert english_tree[0]["children"][0]["name"] == "Biscuits"
    assert english_tree[1]["name"] == "Fallback"

    header_tree = api.get("/core/categories/", HTTP_ACCEPT_LANGUAGE="en-US,en;q=0.9").json()["categories"]
    assert header_tree[0]["name"] == "Biscuits & Snacks"

    assert Category.objects.get(pk=child.id).name == "Biscuits"
    assert fallback.translations == {}


@pytest.mark.django_db
def test_seed_categories_command_is_idempotent_and_preserves_custom():
    import json
    from io import StringIO

    from django.core.management import call_command

    from content.categories_seed import CATEGORY_SEED

    dry_run_out = StringIO()
    call_command("seed_categories", "--dry-run", stdout=dry_run_out)
    assert Category.objects.count() == 0
    assert json.loads(dry_run_out.getvalue())["dry_run"] is True

    created_out = StringIO()
    call_command("seed_categories", stdout=created_out)
    created_summary = json.loads(created_out.getvalue())
    assert created_summary["created"] == len(CATEGORY_SEED)
    assert created_summary["total"] == len(CATEGORY_SEED)
    assert Category.objects.filter(is_active=True).count() == len(CATEGORY_SEED)

    beverages = Category.objects.get(slug="beverages")
    assert beverages.name == "Beverages"
    assert beverages.translations == {"en": "Beverages", "pt-BR": "Bebidas"}
    assert "beverages" in beverages.off_tags
    assert "plant-based-beverages" in beverages.off_tags
    assert Category.objects.filter(slug="biscuits-snacks").count() == 1

    Category.objects.create(slug="custom-category", name="Custom", order=99)
    beverages.name = "Wrong name"
    beverages.save(update_fields=["name", "updated_at"])

    updated_out = StringIO()
    call_command("seed_categories", stdout=updated_out)
    updated_summary = json.loads(updated_out.getvalue())
    assert updated_summary["created"] == 0
    assert updated_summary["updated"] == 1
    assert updated_summary["unchanged"] == len(CATEGORY_SEED) - 1
    assert Category.objects.get(slug="beverages").name == "Beverages"
    assert Category.objects.filter(slug="custom-category").exists()
    assert Category.objects.count() == len(CATEGORY_SEED) + 1


def test_methodology_default_and_active_version(api):
    response = api.get("/core/methodology/")
    assert response.status_code == 200
    body = response.json()
    assert body["version"] == "v1"
    assert "nutriscore" in body["weights"]
    profiles = body["profiles"]
    assert profiles["version"] == "perfis-v1"
    assert [item["id"] for item in profiles["profiles"]] == [
        "protector",
        "selective",
        "performance",
        "investigator",
        "transformer",
        "conscious",
    ]
    assert profiles["thresholds"] == {"secondary_percent": 25, "min_points": 3}
    assert profiles["tiebreak_order"][0] == "protector"
    assert len(profiles["questions"]) == 5
    assert profiles["weights"]["unit"] == 420
    assert profiles["weights"]["goals"] == 2520
    assert profiles["weights"]["restriction_cap"] == 2

    MethodologyVersion.objects.create(
        version="v2", is_active=True, weights={"additive_penalty": 3}, sources=["Kume"], changelog="Ajuste"
    )
    response = api.get("/core/methodology/")
    body = response.json()
    assert body["version"] == "v2"
    assert body["weights"]["additive_penalty"] == 3
    assert body["changelog"] == "Ajuste"
    assert body["profiles"]["version"] == "perfis-v1"
