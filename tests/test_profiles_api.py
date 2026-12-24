import pytest

from accounts.models import User, UserProfile
from core.models import OutboxEvent
from profiles.models import ProfileIdentity
from scoring.services import get_user_profile_dict, normalize_profile_dict
from tests.helpers import make_product, make_token

FULL_ANSWERS = {
    "goals": ["muscle_gain"],
    "behavior": "ingredients",
    "priorities": ["protein", "additives"],
    "restrictions": {"allergies": ["milk"], "intolerances": ["gluten"], "preferences": ["vegan"]},
    "context": "just_me",
}


def _auth_signup(api, uid="firebase-profile-1", payload=None):
    token = make_token(uid, email=f"{uid}@example.com", name="Ana")
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return api.post("/users/", payload or {}, format="json")


def _events(event_type):
    return list(OutboxEvent.objects.filter(event_type=event_type).order_by("created_at"))


# ---------------------------------------------------------------------------
# Signup with the full quiz flow
# ---------------------------------------------------------------------------


def test_signup_accepts_answers_and_chosen_profile(api):
    response = _auth_signup(
        api,
        payload={
            "name": "Ana",
            "country": "BR",
            "answers": FULL_ANSWERS,
            "chosen_profile": "transformer",
            "profile": {"avoid_additives": ["e621"]},
        },
    )
    assert response.status_code == 201
    body = response.json()
    user = User.objects.get(firebase_uid="firebase-profile-1")
    identity = ProfileIdentity.objects.get(user=user)
    assert identity.version == "perfis-v1"
    assert identity.chosen_profile == "transformer"
    assert identity.answers["restrictions"]["allergies"] == ["milk"]
    assert identity.result["primary"] == "transformer"
    assert identity.result["calculated_primary"] == "performance"

    assert body["identity"]["version"] == "perfis-v1"
    assert body["identity"]["status"] == "complete"
    assert body["identity"]["primary"] == "transformer"
    assert body["identity"]["primary_source"] == "chosen"
    assert body["identity"]["calculated_primary"] == "performance"
    assert body["identity"]["secondary"] == "performance"
    assert body["flags"]["profile_complete"] is True
    assert body["profile"]["chosen_profile"] == "transformer"
    assert body["profile"]["answers"] == {
        "goals": ["muscle_gain"],
        "behavior": "ingredients",
        "priorities": ["protein", "additives"],
        "restrictions": {
            "none": False,
            "allergies": ["milk"],
            "intolerances": ["gluten"],
            "preferences": ["vegan"],
        },
        "context": "just_me",
    }
    assert body["profile"]["goals"] == ["muscle_gain"]
    assert body["profile"]["priorities"] == ["protein", "additives"]
    assert body["profile"]["behavior"] == "ingredients"
    assert body["profile"]["context"] == "just_me"
    assert body["profile"]["intolerances"] == ["gluten"]
    assert body["profile"]["preferences"] == ["vegan"]
    assert body["profile"]["restrictions_none"] is False
    assert body["profile"]["quiz_version"] == "perfis-v1"
    # Legacy mirrors are derived deterministically for old clients/scoring.
    assert body["profile"]["goal"] == "muscle_gain"
    assert body["profile"]["allergies"] == ["milk"]
    assert body["profile"]["restrictions"] == ["gluten_free", "vegan"]
    assert body["profile"]["avoid_additives"] == ["INS 621"]
    assert body["profile"]["version"] == 1

    profile = UserProfile.objects.get(user=user)
    assert profile.quiz_version == "perfis-v1"
    assert profile.goal == "muscle_gain"
    assert profile.allergies == ["milk"]
    assert profile.intolerances == ["gluten"]
    assert profile.preferences == ["vegan"]
    assert profile.answers["goals"] == ["muscle_gain"]


def test_signup_incomplete_answers_returns_conscious_and_ignores_chosen(api):
    response = _auth_signup(
        api,
        uid="firebase-profile-2",
        payload={"answers": {"restrictions": {"none": True}}, "chosen_profile": "performance"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["identity"]["status"] == "incomplete"
    assert body["identity"]["primary"] == "conscious"
    assert body["identity"]["primary_source"] == "calculated"
    assert body["identity"]["calculated_primary"] == "conscious"
    assert body["identity"]["secondary"] is None
    assert body["identity"]["show_composition"] is False
    assert body["identity"]["plan"] == []
    assert body["profile"]["chosen_profile"] is None
    assert body["flags"]["profile_complete"] is False
    assert ProfileIdentity.objects.get(user__firebase_uid="firebase-profile-2").chosen_profile == ""

    legacy = api.get("/users/login/")
    assert legacy.status_code == 200
    assert legacy.json()["identity"]["status"] == "incomplete"


def test_signup_invalid_answers_returns_invalid_answer_and_creates_nothing(api):
    response = _auth_signup(
        api,
        uid="firebase-profile-3",
        payload={"answers": {"goals": ["unknown"], "restrictions": {"allergies": ["milk"]}}},
    )
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "INVALID_ANSWER"
    assert "goals" in body["errors"]
    assert not User.objects.filter(firebase_uid="firebase-profile-3").exists()

    response = _auth_signup(
        api,
        uid="firebase-profile-3",
        payload={"answers": {"restrictions": {"none": True, "allergies": ["milk"]}}},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_ANSWER"
    assert "restrictions" in response.json()["errors"]

    response = _auth_signup(api, uid="firebase-profile-3", payload={"chosen_profile": "nope"})
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_ANSWER"
    assert "chosen_profile" in response.json()["errors"]
    assert not User.objects.filter(firebase_uid="firebase-profile-3").exists()


def test_signup_legacy_profile_keeps_working_without_identity(api):
    response = _auth_signup(
        api,
        uid="firebase-profile-4",
        payload={
            "name": "Legado",
            "profile": {
                "goal": "muscle_gain",
                "restrictions": ["lactose"],
                "allergies": ["milk"],
                "avoid_additives": ["e621"],
            },
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["identity"] is None
    assert body["profile"]["goal"] == "muscle_gain"
    assert body["profile"]["restrictions"] == ["lactose"]
    assert body["profile"]["allergies"] == ["milk"]
    assert body["profile"]["avoid_additives"] == ["INS 621"]
    assert body["profile"]["quiz_version"] == ""
    assert body["flags"]["profile_complete"] is True
    assert not ProfileIdentity.objects.filter(user__firebase_uid="firebase-profile-4").exists()


# ---------------------------------------------------------------------------
# Login / profile GET and language
# ---------------------------------------------------------------------------


def test_login_and_profile_get_return_identity_and_localized_payload(auth_client, user):
    assert auth_client.get("/users/profile/").json()["identity"] is None
    put = auth_client.put("/users/profile/", {"answers": FULL_ANSWERS}, format="json")
    assert put.status_code == 200
    assert put.json()["identity"]["primary"] == "performance"

    login = auth_client.get("/users/login/")
    assert login.status_code == 200
    body = login.json()
    assert body["identity"]["primary"] == "performance"
    assert body["identity"]["share"]["name"] == "O Performance"
    assert body["profile"]["goals"] == ["muscle_gain"]
    assert body["profile"]["answers"]["goals"] == ["muscle_gain"]
    assert "identity" not in body["profile"]

    profile = auth_client.get("/users/profile/")
    assert profile.status_code == 200
    data = profile.json()
    assert data["goal"] == "muscle_gain"
    assert data["restrictions"] == ["gluten_free", "vegan"]
    assert data["allergies"] == ["milk"]
    assert data["answers"]["goals"] == ["muscle_gain"]
    assert data["chosen_profile"] is None
    assert data["identity"]["share"]["name"] == "O Performance"

    auth_client.patch("/users/settings/", {"language": "en"}, format="json")
    english = auth_client.get("/users/login/").json()
    assert english["identity"]["share"]["name"] == "The Performance"
    assert english["identity"]["highlights"][0]["text"] == "Muscle gain"
    assert english["identity"]["confidence"]["label"].startswith("Analysis based on 5 of 5 answers")
    assert english["identity"]["plan"][0]["title"] == "Protein in focus"
    assert english["profile"]["goals"] == ["muscle_gain"]


# ---------------------------------------------------------------------------
# Profile PUT: recalculation, override, events
# ---------------------------------------------------------------------------


def test_put_profile_answers_recalculates_and_flags_primary_change(auth_client, user):
    first = auth_client.put("/users/profile/", {"answers": FULL_ANSWERS}, format="json")
    assert first.status_code == 200
    body = first.json()
    assert body["identity"]["primary"] == "performance"
    assert body["identity"]["secondary"] == "investigator"
    assert body["primary_changed"] is False
    assert body["profile_switched"] is False
    assert body["version"] == 2
    user.profile.refresh_from_db()
    assert user.profile.version == 2
    assert user.profile.goal == "muscle_gain"
    assert user.profile.restrictions == ["gluten_free", "vegan"]
    assert user.profile.allergies == ["milk"]
    assert user.profile.intolerances == ["gluten"]
    assert user.profile.preferences == ["vegan"]
    assert OutboxEvent.objects.filter(
        aggregate_id=str(user.id), event_type="user.profile_updated"
    ).count() == 1
    assert not _events("profile.primary_changed")

    second = auth_client.put("/users/profile/", {"answers": {"goals": ["diabetes"]}}, format="json")
    assert second.status_code == 200
    data = second.json()
    assert data["identity"]["primary"] == "selective"
    assert data["identity"]["primary_source"] == "calculated"
    assert data["primary_changed"] is True
    assert data["profile_switched"] is False
    assert data["version"] == 3
    assert data["goal"] == ""
    assert data["goals"] == ["diabetes"]
    assert data["priorities"] == []
    assert data["restrictions"] == []
    assert data["allergies"] == []
    events = _events("profile.primary_changed")
    assert len(events) == 1
    assert events[0].payload["from"] == "performance"
    assert events[0].payload["to"] == "selective"
    assert events[0].payload["calculated_primary"] == "selective"
    assert events[0].payload["had_chosen_profile"] is False
    assert events[0].payload["version"] == "perfis-v1"

    # Re-sending the same answers does not change the calculated primary.
    third = auth_client.put("/users/profile/", {"answers": {"goals": ["diabetes"]}}, format="json")
    assert third.json()["primary_changed"] is False
    assert len(_events("profile.primary_changed")) == 1


def test_put_profile_chosen_override_switch_and_clear(auth_client, user):
    auth_client.put("/users/profile/", {"answers": {"goals": ["diabetes"]}}, format="json")

    override = auth_client.put("/users/profile/", {"chosen_profile": "protector"}, format="json")
    assert override.status_code == 200
    body = override.json()
    assert body["identity"]["primary"] == "protector"
    assert body["identity"]["primary_source"] == "chosen"
    assert body["identity"]["calculated_primary"] == "selective"
    assert body["identity"]["composition"][0] == {"profile": "selective", "points": 6, "percent": 100}
    assert body["primary_changed"] is False
    assert body["profile_switched"] is True
    assert body["chosen_profile"] == "protector"
    assert body["answers"]["goals"] == ["diabetes"]
    switched = _events("profile.switched")
    assert len(switched) == 1
    payload = switched[0].payload
    assert payload["from_profile"] == "selective"
    assert payload["to"] == "protector"
    assert payload["percent_from"] == 100
    assert payload["percent_to"] == 0
    assert payload["calculated_primary"] == "selective"
    assert payload["version"] == "perfis-v1"

    # Sending the same chosen profile again is not a switch.
    same = auth_client.put("/users/profile/", {"chosen_profile": "protector"}, format="json")
    assert same.json()["profile_switched"] is False
    assert len(_events("profile.switched")) == 1

    cleared = auth_client.put("/users/profile/", {"chosen_profile": None}, format="json")
    assert cleared.status_code == 200
    cleared_body = cleared.json()
    assert cleared_body["identity"]["primary"] == "selective"
    assert cleared_body["identity"]["primary_source"] == "calculated"
    assert cleared_body["profile_switched"] is True
    assert cleared_body["chosen_profile"] is None
    assert len(_events("profile.switched")) == 2
    second = _events("profile.switched")[1].payload
    assert second["from_profile"] == "protector"
    assert second["to"] == "selective"


def test_put_profile_chosen_equal_to_calculated_is_not_an_override_or_switch(auth_client, user):
    auth_client.put("/users/profile/", {"answers": {"goals": ["diabetes"]}}, format="json")
    response = auth_client.put("/users/profile/", {"chosen_profile": "selective"}, format="json")
    assert response.status_code == 200
    body = response.json()
    assert body["identity"]["primary"] == "selective"
    assert body["identity"]["primary_source"] == "calculated"
    assert body["chosen_profile"] is None
    assert body["profile_switched"] is False
    assert _events("profile.switched") == []


def test_put_profile_answers_with_chosen_profile_null_clears_override(auth_client, user):
    auth_client.put(
        "/users/profile/",
        {"answers": {"goals": ["diabetes"]}, "chosen_profile": "protector"},
        format="json",
    )
    response = auth_client.put(
        "/users/profile/",
        {"answers": FULL_ANSWERS, "chosen_profile": None},
        format="json",
    )
    assert response.status_code == 200
    body = response.json()
    assert body["chosen_profile"] is None
    assert body["identity"]["primary"] == "performance"
    assert body["identity"]["primary_source"] == "calculated"
    assert body["profile_switched"] is True
    assert body["primary_changed"] is True


def test_put_profile_validation_errors(auth_client, user):
    invalid = auth_client.put("/users/profile/", {"answers": {"context": "invalid"}}, format="json")
    assert invalid.status_code == 400
    assert invalid.json()["code"] == "INVALID_ANSWER"
    assert "context" in invalid.json()["errors"]
    assert not ProfileIdentity.objects.filter(user=user).exists()

    no_identity = auth_client.put("/users/profile/", {"chosen_profile": "protector"}, format="json")
    assert no_identity.status_code == 400
    assert no_identity.json()["code"] == "VALIDATION_ERROR"
    assert "chosen_profile" in no_identity.json()["errors"]

    auth_client.put("/users/profile/", {"answers": {"goals": ["diabetes"]}}, format="json")
    bad_chosen = auth_client.put("/users/profile/", {"chosen_profile": "nope"}, format="json")
    assert bad_chosen.status_code == 400
    assert bad_chosen.json()["code"] == "INVALID_ANSWER"
    assert "chosen_profile" in bad_chosen.json()["errors"]


def test_put_profile_legacy_payload_preserves_identity(auth_client, user):
    auth_client.put("/users/profile/", {"answers": FULL_ANSWERS}, format="json")
    legacy = auth_client.put(
        "/users/profile/",
        {"goal": "weight_loss", "restrictions": ["lactose"], "allergies": ["eggs"], "avoid_additives": []},
        format="json",
    )
    assert legacy.status_code == 200
    body = legacy.json()
    assert body["goal"] == "weight_loss"
    assert body["restrictions"] == ["lactose"]
    assert body["allergies"] == ["eggs"]
    # The persisted quiz identity remains available for the new clients.
    assert body["identity"]["primary"] == "performance"
    assert ProfileIdentity.objects.filter(user=user).exists()
    assert body["primary_changed"] is False
    assert body["profile_switched"] is False


def test_put_profile_language_parameter_localizes_identity(auth_client, user):
    response = auth_client.put(
        "/users/profile/",
        {"answers": FULL_ANSWERS, "language": "en"},
        format="json",
    )
    assert response.status_code == 200
    body = response.json()
    assert body["identity"]["share"]["name"] == "The Performance"
    assert body["identity"]["plan"][0]["title"] == "Protein in focus"


# ---------------------------------------------------------------------------
# Batch recalculation task and versioning
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_recalculate_all_profiles_task_and_events(user, auth_client):
    from profiles.tasks import recalculate_all_profiles

    auth_client.put("/users/profile/", {"answers": {"goals": ["diabetes"]}}, format="json")
    identity = ProfileIdentity.objects.get(user=user)
    # Simulate a persisted result from an older version.
    ProfileIdentity.objects.filter(pk=identity.pk).update(
        version="perfis-v0",
        result={
            "calculated_primary": "transformer",
            "primary": "transformer",
            "composition": [{"profile": "selective", "points": 6, "percent": 100}],
        },
    )
    OutboxEvent.objects.all().delete()

    result = recalculate_all_profiles()
    assert result == {"recalculated": 1, "version": "perfis-v1"}
    identity.refresh_from_db()
    assert identity.version == "perfis-v1"
    assert identity.answers == {
        "goals": ["diabetes"],
        "behavior": None,
        "priorities": None,
        "restrictions": None,
        "context": None,
    }
    assert identity.result["primary"] == "selective"
    assert identity.result["status"] == "complete"
    user.profile.refresh_from_db()
    assert user.profile.goals == ["diabetes"]
    assert user.profile.quiz_version == "perfis-v1"
    assert [event.event_type for event in OutboxEvent.objects.all()].count("profile.primary_changed") == 1
    changed = OutboxEvent.objects.get(event_type="profile.primary_changed")
    assert changed.payload["from"] == "transformer"
    assert changed.payload["to"] == "selective"
    assert changed.payload["had_chosen_profile"] is False
    recalculated = OutboxEvent.objects.get(event_type="profile.recalculated")
    assert recalculated.payload["version"] == "perfis-v1"
    assert recalculated.payload["from_version"] == "perfis-v0"
    assert recalculated.payload["primary"] == "selective"
    assert recalculated.payload["status"] == "complete"

    # Idempotent: already at current version -> nothing to do.
    OutboxEvent.objects.all().delete()
    assert recalculate_all_profiles() == {"recalculated": 0, "version": "perfis-v1"}
    assert OutboxEvent.objects.count() == 0

    forced = recalculate_all_profiles(force=True)
    assert forced["recalculated"] == 1
    assert OutboxEvent.objects.filter(event_type="profile.recalculated").count() == 1


@pytest.mark.django_db
def test_recalculate_all_profiles_preserves_chosen_and_skips_primary_changed(auth_client, user):
    from profiles.tasks import recalculate_all_profiles

    auth_client.put(
        "/users/profile/",
        {"answers": {"goals": ["diabetes"]}, "chosen_profile": "protector"},
        format="json",
    )
    identity = ProfileIdentity.objects.get(user=user)
    ProfileIdentity.objects.filter(pk=identity.pk).update(
        version="perfis-v0",
        result={"calculated_primary": "transformer", "primary": "protector"},
    )
    OutboxEvent.objects.all().delete()

    assert recalculate_all_profiles() == {"recalculated": 1, "version": "perfis-v1"}
    identity.refresh_from_db()
    assert identity.chosen_profile == "protector"
    assert identity.result["primary"] == "protector"
    assert identity.result["primary_source"] == "chosen"
    assert identity.result["calculated_primary"] == "selective"
    assert OutboxEvent.objects.filter(event_type="profile.primary_changed").count() == 0
    assert OutboxEvent.objects.filter(event_type="profile.recalculated").count() == 1


# ---------------------------------------------------------------------------
# Scoring integration with the typed Perfis v1 fields
# ---------------------------------------------------------------------------


def test_scoring_normalizes_typed_quiz_profile_without_double_counting():
    profile = normalize_profile_dict(
        {
            "goal": "muscle_gain",
            "restrictions": ["gluten_free", "vegan"],
            "allergies": ["milk"],
            "avoid_additives": ["INS 621"],
            "goals": ["muscle_gain"],
            "priorities": ["protein"],
            "behavior": "ingredients",
            "context": "just_me",
            "intolerances": ["gluten"],
            "preferences": ["vegan"],
            "answers": {"goals": ["muscle_gain"]},
            "quiz_version": "perfis-v1",
        }
    )
    assert profile["goal"] == ""
    assert profile["restrictions"] == []
    assert profile["allergies"] == ["milk"]
    assert profile["goals"] == ["muscle_gain"]
    assert profile["priorities"] == ["protein"]
    assert profile["intolerances"] == ["gluten"]
    assert profile["preferences"] == ["vegan"]

    # Direct raw answers-only dict also works.
    from_answers = normalize_profile_dict(
        {
            "answers": {
                "goals": ["less_ultra_processed"],
                "behavior": "price",
                "priorities": ["sodium"],
                "restrictions": {"allergies": ["milk"], "intolerances": ["lactose"], "preferences": ["vegan"]},
                "context": "family_kids",
            }
        }
    )
    assert from_answers["allergies"] == ["milk"]
    assert from_answers["goals"] == ["less_ultra_processed"]
    assert from_answers["intolerances"] == ["lactose"]
    assert from_answers["preferences"] == ["vegan"]
    assert from_answers["goal"] == ""
    assert from_answers["restrictions"] == []


def test_stored_user_profile_drives_scoring_from_typed_fields(auth_client, user):
    auth_client.put(
        "/users/profile/",
        {
            "answers": {
                "goals": ["muscle_gain"],
                "behavior": "ingredients",
                "priorities": ["protein", "additives", "sodium", "processing"],
                "restrictions": {
                    "allergies": ["milk"],
                    "intolerances": ["lactose", "gluten"],
                    "preferences": ["vegan"],
                },
                "context": "just_me",
            },
            "avoid_additives": ["INS 621"],
        },
        format="json",
    )
    scoring_profile = get_user_profile_dict(user)
    assert scoring_profile["goal"] == ""
    assert scoring_profile["restrictions"] == []
    assert scoring_profile["allergies"] == ["milk"]
    assert scoring_profile["intolerances"] == ["gluten", "lactose"]
    assert scoring_profile["preferences"] == ["vegan"]
    assert scoring_profile["goals"] == ["muscle_gain"]
    assert scoring_profile["priorities"] == ["protein", "sodium", "additives", "processing"]
    user.profile.refresh_from_db()
    assert user.profile.restrictions == ["gluten_free", "lactose", "vegan"]

    make_product(
        name="Biscoito",
        barcode="7890000005555",
        grade="d",
        nova=4,
        additives=["INS 621"],
        allergens=["milk"],
        traces=["gluten"],
        ingredients_text="leite, açúcar",
        nutrition={"proteins_100g": 4, "sugars_100g": 25, "energy_kcal_100g": 500, "salt_100g": 2},
        attributes={"vegan": False, "vegetarian": False},
    )
    response = auth_client.get("/products/barcode/7890000005555/")
    assert response.status_code == 200
    body = response.json()
    assert body["for_you"]["label"] == "avoid"
    assert body["for_you"]["percent"] == 0
    reasons = body["for_you"]["reasons"]
    assert "Contém aditivo a evitar: INS 621." in reasons
    assert "Contém lactose (intolerância do perfil)." in reasons
    assert "Pode conter traços de glúten (intolerância do perfil)." in reasons
    assert "Não é vegano (restrição do perfil)." in reasons
    assert "Contém alérgeno do perfil: milk." in reasons
    assert "Alto teor de açúcar." in reasons
    assert "Alto teor de sódio." in reasons
    assert "Contém aditivos (prioridade do perfil)." in reasons
    assert "Ultraprocessado (NOVA 4)." in reasons
    assert body["safety"]["status"] == "alert"
    assert body["safety"]["alerts"][0]["type"] == "allergy"
    assert body["safety"]["alerts"][0]["severity"] == "high"
    assert [(alert["type"], alert["code"], alert["severity"]) for alert in body["safety"]["alerts"]] == [
        ("allergy", "milk", "high"),
        ("intolerance", "gluten", "low"),
        ("intolerance", "lactose", "medium"),
        ("additive", "INS 621", "medium"),
    ]

    # English localization of the same typed reasons.
    auth_client.patch("/users/settings/", {"language": "en"}, format="json")
    english = auth_client.get("/products/barcode/7890000005555/").json()
    assert "Contains lactose (profile intolerance)." in english["for_you"]["reasons"]
    assert "May contain traces of gluten (profile intolerance)." in english["for_you"]["reasons"]
    assert "Not vegan (profile restriction)." in english["for_you"]["reasons"]
    assert "High sodium content." in english["for_you"]["reasons"]
    assert "Contains additives (profile priority)." in english["for_you"]["reasons"]
    assert "Contains profile allergen: milk." in english["for_you"]["reasons"]
    assert english["safety"]["alerts"][0]["message"] == "Contains milk (profile allergy)."


def test_scoring_safety_distinguishes_allergies_and_intolerances():
    from scoring.engine import evaluate_for_you, evaluate_safety

    product = {
        "attributes": {"nutriscore_grade": "b", "nova_group": 1},
        "additives": [],
        "allergens": ["milk"],
        "traces": ["gluten"],
        "ingredients_text": "leite",
        "nutrition": {"proteins_100g": 12, "sugars_100g": 1, "energy_kcal_100g": 100},
    }
    profile = {
        "allergies": ["milk"],
        "intolerances": ["lactose", "gluten", "caffeine"],
        "preferences": ["vegan"],
        "avoid_additives": [],
    }
    safety = evaluate_safety(product, profile)
    assert safety["status"] == "alert"
    alerts = {(alert["type"], alert["code"], alert["severity"], alert["present_in"]) for alert in safety["alerts"]}
    assert ("allergy", "milk", "high", "ingredients") in alerts
    assert ("intolerance", "lactose", "medium", "ingredients") in alerts
    # Gluten is in traces only -> low trace alert for the intolerance.
    assert ("intolerance", "gluten", "low", "traces") in alerts
    assert not any(alert["type"] == "intolerance" and alert["code"] == "caffeine" for alert in safety["alerts"])
    # Preferences never appear as safety alerts.
    assert not any(alert["code"] == "vegan" for alert in safety["alerts"])

    english = evaluate_safety(
        product,
        {"allergies": ["milk"], "intolerances": ["lactose", "gluten"], "preferences": [], "avoid_additives": []},
        language="en",
    )
    messages = [alert["message"] for alert in english["alerts"]]
    assert "Contains milk (profile allergy)." in messages
    assert "Contains lactose (profile intolerance)." in messages
    assert "May contain traces of gluten (profile intolerance)." in messages

    # Intolerance-only profile produces a warning (medium), not a high allergy alert.
    warning = evaluate_safety(product, {"allergies": [], "intolerances": ["lactose"], "preferences": []})
    assert warning["status"] == "warning"
    assert warning["alerts"][0]["type"] == "intolerance"
    assert warning["alerts"][0]["severity"] == "medium"

    # Trace-only allergy keeps medium severity.
    trace_only = evaluate_safety(
        {"attributes": {}, "additives": [], "allergens": [], "traces": ["milk"], "ingredients_text": "", "nutrition": {}},
        {"allergies": ["milk"], "intolerances": [], "preferences": []},
    )
    assert trace_only["alerts"][0]["severity"] == "medium"
    assert trace_only["alerts"][0]["present_in"] == "traces"

    # Typed restrictions in for_you force "avoid" even when the percent stays high.
    vegetarian = evaluate_for_you(
        {**product, "allergens": [], "traces": [], "ingredients_text": "arroz", "attributes": {"nova_group": 1, "vegetarian": False}},
        {
            "allergies": [],
            "goals": [],
            "priorities": [],
            "intolerances": [],
            "preferences": ["vegetarian"],
            "avoid_additives": [],
            "quiz_version": "perfis-v1",
        },
    )
    assert vegetarian["percent"] == 60
    assert vegetarian["label"] == "avoid"
    assert "Não é vegetariano (restrição do perfil)." in vegetarian["reasons"]

    caffeine = evaluate_for_you(
        {**product, "allergens": [], "traces": [], "ingredients_text": "café", "attributes": {"nova_group": 1}},
        {
            "allergies": [],
            "goals": [],
            "priorities": [],
            "intolerances": ["caffeine"],
            "preferences": [],
            "avoid_additives": [],
            "quiz_version": "perfis-v1",
        },
    )
    assert caffeine["percent"] == 75
    assert caffeine["label"] == "avoid"
    assert "Contém cafeína (intolerância do perfil)." in caffeine["reasons"]


def test_scoring_typed_goals_and_priorities_rules():
    from scoring.engine import evaluate_for_you

    data = {
        "attributes": {"nutriscore_grade": "b", "nova_group": 4},
        "additives": ["INS 621"],
        "allergens": [],
        "traces": [],
        "ingredients_text": "arroz",
        "nutrition": {"proteins_100g": 15, "sugars_100g": 20, "energy_kcal_100g": 500, "salt_100g": 2},
    }
    profile = {
        "goal": "",
        "restrictions": [],
        "allergies": [],
        "avoid_additives": [],
        "quiz_version": "perfis-v1",
        "goals": ["muscle_gain", "weight_loss"],
        "priorities": ["protein", "added_sugar", "sodium", "additives", "processing", "calories"],
        "intolerances": [],
        "preferences": [],
    }
    result = evaluate_for_you(data, profile)
    # 100; muscle_gain sugar -10; weight_loss sugar -15, calories -15, protein +5;
    # priorities: protein +5, sugar -15, sodium -15, additives -5, processing -10, calories -10
    assert result["percent"] == 15
    assert result["label"] == "avoid"
    reasons = result["reasons"]
    assert "Boa fonte de proteína para o objetivo." in reasons
    assert "Boa fonte de proteína." in reasons
    assert "Alto teor de açúcar." in reasons
    assert "Alto valor calórico." in reasons
    assert "Alto teor de sódio." in reasons
    assert "Contém aditivos (prioridade do perfil)." in reasons
    assert "Ultraprocessado (NOVA 4)." in reasons
    # Reasons are not duplicated even when both goal and priority trigger the same rule.
    assert reasons.count("Alto teor de açúcar.") == 1

    english = evaluate_for_you(data, profile, language="en")
    assert "Good source of protein for the goal." in english["reasons"]
    assert "High sugar content." in english["reasons"]
    assert "High sodium content." in english["reasons"]
    assert "Contains additives (profile priority)." in english["reasons"]

    healthy = evaluate_for_you(
        {
            **data,
            "nutrition": {"proteins_100g": 12, "sugars_100g": 1, "energy_kcal_100g": 100},
            "attributes": {"nova_group": 1},
            "additives": [],
        },
        {
            "goal": "",
            "restrictions": [],
            "allergies": [],
            "avoid_additives": [],
            "quiz_version": "perfis-v1",
            "goals": ["healthy_eating"],
            "priorities": ["protein"],
            "intolerances": [],
            "preferences": [],
        },
    )
    assert healthy["percent"] == 100
    assert healthy["label"] == "compatible"
    assert healthy["reasons"] == ["Boa fonte de proteína."]


def test_anonymous_for_you_accepts_typed_answers(api):
    make_product(
        name="Refri",
        barcode="7890000006666",
        grade="e",
        nova=4,
        allergens=["milk"],
        ingredients_text="leite, açúcar",
        nutrition={"proteins_100g": 0, "sugars_100g": 30, "energy_kcal_100g": 200, "salt_100g": 0.1},
    )
    body = {
        "answers": {
            "goals": ["diabetes"],
            "priorities": ["added_sugar"],
            "restrictions": {"allergies": ["milk"], "intolerances": ["lactose"], "preferences": ["vegan"]},
        },
        "language": "en",
    }
    response = api.post("/products/barcode/7890000006666/for-you/", body, format="json")
    assert response.status_code == 200
    data = response.json()
    assert data["for_you"]["label"] == "avoid"
    assert "Contains lactose (profile intolerance)." in data["for_you"]["reasons"]
    assert "High sugar content." in data["for_you"]["reasons"]
    assert data["safety"]["alerts"][0]["type"] == "allergy"
    assert data["safety"]["alerts"][0]["severity"] == "high"
    assert any(alert["type"] == "intolerance" for alert in data["safety"]["alerts"])

    invalid = api.post(
        "/products/barcode/7890000006666/for-you/",
        {"answers": {"goals": ["nope"]}},
        format="json",
    )
    assert invalid.status_code == 400
    assert invalid.json()["code"] == "INVALID_ANSWER"

    # Legacy payload still works.
    legacy = api.post(
        "/products/barcode/7890000006666/for-you/",
        {"goal": "weight_loss", "allergies": ["milk"], "restrictions": [], "avoid_additives": []},
        format="json",
    )
    assert legacy.status_code == 200
    assert legacy.json()["for_you"]["label"] == "avoid"
    assert "Contém alérgeno do perfil: milk." in legacy.json()["for_you"]["reasons"]
