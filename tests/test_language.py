import pytest

from scoring.engine import evaluate_for_you, evaluate_safety
from tests.helpers import make_product


def _data(**overrides):
    base = {
        "attributes": {"nutriscore_grade": "c", "nova_group": 3},
        "additives": ["INS 621"],
        "allergens": ["milk"],
        "traces": ["gluten"],
        "ingredients_text": "leite, açúcar",
        "nutrition": {"proteins_100g": 12, "sugars_100g": 20, "energy_kcal_100g": 500},
    }
    base.update(overrides)
    return base


PROFILE = {
    "goal": "muscle_gain",
    "restrictions": ["lactose"],
    "allergies": ["milk", "gluten"],
    "avoid_additives": ["INS 621"],
}


def test_for_you_reasons_in_english():
    result = evaluate_for_you(_data(), PROFILE, language="en")
    reasons = result["reasons"]
    assert any("Contains additive to avoid: INS 621." in reason for reason in reasons)
    assert any("Contains lactose/milk (profile restriction)." in reason for reason in reasons)
    assert any("High sugar content." in reason for reason in reasons)
    assert any("Contains profile allergen: milk." in reason for reason in reasons)
    assert any("May contain traces of gluten." in reason for reason in reasons)
    assert result["label"] == "avoid"


def test_for_you_reasons_in_portuguese_by_default_and_for_other_locales():
    default = evaluate_for_you(_data(), PROFILE)
    assert any("Contém aditivo a evitar: INS 621." in reason for reason in default["reasons"])
    assert any("Contém lactose/leite (restrição do perfil)." in reason for reason in default["reasons"])

    fallback = evaluate_for_you(_data(), PROFILE, language="es-AR")
    assert any("Contém" in reason for reason in fallback["reasons"])


def test_all_goal_reasons_in_english_and_portuguese():
    muscle_low = evaluate_for_you(
        _data(nutrition={"proteins_100g": 1, "sugars_100g": 1}, ingredients_text="arroz", allergens=[], additives=[]),
        {"goal": "muscle_gain", "restrictions": [], "allergies": [], "avoid_additives": []},
        language="en-US",
    )
    assert "Low protein for the goal." in muscle_low["reasons"]

    weight_good = evaluate_for_you(
        _data(nutrition={"proteins_100g": 10, "sugars_100g": 1, "energy_kcal_100g": 100}, ingredients_text="arroz", allergens=[], additives=[]),
        {"goal": "weight_loss", "restrictions": [], "allergies": [], "avoid_additives": []},
        language="en",
    )
    assert "Good source of protein." in weight_good["reasons"]

    weight_bad = evaluate_for_you(
        _data(nutrition={"proteins_100g": 2, "sugars_100g": 20, "energy_kcal_100g": 500}, ingredients_text="arroz", allergens=[], additives=[]),
        {"goal": "weight_loss", "restrictions": [], "allergies": [], "avoid_additives": []},
        language="en",
    )
    assert "High sugar content." in weight_bad["reasons"]
    assert "High calorie content." in weight_bad["reasons"]

    healthy = evaluate_for_you(
        _data(attributes={"nutriscore_grade": "e", "nova_group": 4}, ingredients_text="arroz", allergens=[], additives=[]),
        {"goal": "healthy_eating", "restrictions": [], "allergies": [], "avoid_additives": []},
        language="en",
    )
    assert "Ultra-processed (NOVA 4)." in healthy["reasons"]

    vegan = evaluate_for_you(
        _data(attributes={"vegan": False, "vegetarian": False}, ingredients_text="arroz", allergens=[], additives=[]),
        {"goal": "", "restrictions": ["vegan", "vegetarian", "gluten_free"], "allergies": [], "avoid_additives": []},
        language="en",
    )
    assert "Not vegan (profile restriction)." in vegan["reasons"]
    assert "Not vegetarian (profile restriction)." in vegan["reasons"]
    # traces contains gluten (from _data traces=["gluten"]) -> restriction checked only via allergens/ingredients_text
    # add gluten to ingredients_text for the restriction branch
    gluten = evaluate_for_you(
        _data(ingredients_text="gluten", allergens=[], traces=[]),
        {"goal": "", "restrictions": ["gluten_free"], "allergies": [], "avoid_additives": []},
        language="en",
    )
    assert "Contains gluten (profile restriction)." in gluten["reasons"]


def test_safety_messages_in_english():
    result = evaluate_safety(_data(), {"allergies": ["milk", "gluten"], "avoid_additives": ["INS 621"]}, language="en")
    messages = [alert["message"] for alert in result["alerts"]]
    assert "Contains milk (profile allergy)." in messages
    assert "May contain traces of gluten." in messages
    assert "Contains additive to avoid: INS 621." in messages
    assert result["status"] == "alert"


def test_safety_messages_default_portuguese():
    result = evaluate_safety(_data(), {"allergies": ["milk"], "avoid_additives": []})
    assert result["alerts"][0]["message"] == "Contém milk (alergia do perfil)."


@pytest.fixture
def product_with_alerts():
    return make_product(
        name="Biscoito com Leite",
        barcode="7891234567890",
        additives=["INS 621"],
        allergens=["milk"],
        ingredients_text="leite, açúcar",
        nutrition={"proteins_100g": 12, "sugars_100g": 20},
    )


def test_authenticated_product_payload_uses_user_language(auth_client, user, product_with_alerts):
    auth_client.put(
        "/users/profile/",
        {"goal": "muscle_gain", "restrictions": ["lactose"], "allergies": ["milk"], "avoid_additives": ["INS 621"]},
        format="json",
    )
    auth_client.patch("/users/settings/", {"language": "en"}, format="json")
    response = auth_client.get("/products/barcode/7891234567890/")
    assert response.status_code == 200
    body = response.json()
    assert body["for_you"]["label"] == "avoid"
    assert any("Contains profile allergen: milk." in reason for reason in body["for_you"]["reasons"])
    assert any("Contains additive to avoid: INS 621." in reason for reason in body["for_you"]["reasons"])
    assert body["safety"]["alerts"][0]["message"] == "Contains milk (profile allergy)."
    assert "Contains additive to avoid: INS 621." in [alert["message"] for alert in body["safety"]["alerts"]]

    detail = auth_client.get(f"/products/{product_with_alerts.id}/")
    assert detail.status_code == 200
    assert any("Contains profile allergen" in reason for reason in detail.json()["for_you"]["reasons"])

    # Switching back to pt-BR restores Portuguese messages
    auth_client.patch("/users/settings/", {"language": "pt-BR"}, format="json")
    pt = auth_client.get("/products/barcode/7891234567890/").json()
    assert any("Contém alérgeno do perfil: milk." in reason for reason in pt["for_you"]["reasons"])


def test_history_and_favorites_use_user_language(auth_client, user, product_with_alerts):
    auth_client.put("/users/profile/", {"goal": "", "allergies": ["milk"], "restrictions": [], "avoid_additives": []}, format="json")
    auth_client.patch("/users/settings/", {"language": "en"}, format="json")
    auth_client.get("/products/barcode/7891234567890/")
    auth_client.post("/favorites/", {"product_id": str(product_with_alerts.id)}, format="json")
    history = auth_client.get("/history/").json()
    assert history["results"][0]["product"]["safety"]["alerts"][0]["message"] == "Contains milk (profile allergy)."
    favorites = auth_client.get("/favorites/").json()
    assert favorites["results"][0]["product"]["safety"]["alerts"][0]["message"] == "Contains milk (profile allergy)."


def test_anonymous_for_you_language_param_and_header(api, product_with_alerts):
    body = {"goal": "muscle_gain", "allergies": ["milk"], "language": "en"}
    response = api.post("/products/barcode/7891234567890/for-you/", body, format="json")
    assert response.status_code == 200
    assert "Contains profile allergen: milk." in response.json()["for_you"]["reasons"]
    assert response.json()["safety"]["alerts"][0]["message"] == "Contains milk (profile allergy)."

    header = api.post(
        "/products/barcode/7891234567890/for-you/",
        {"goal": "muscle_gain", "allergies": ["milk"]},
        format="json",
        HTTP_ACCEPT_LANGUAGE="en-US,en;q=0.9",
    )
    assert header.status_code == 200
    assert header.json()["safety"]["alerts"][0]["message"] == "Contains milk (profile allergy)."

    pt = api.post("/products/barcode/7891234567890/for-you/", {"goal": "muscle_gain", "allergies": ["milk"]}, format="json")
    assert pt.json()["safety"]["alerts"][0]["message"] == "Contém milk (alergia do perfil)."


def test_compare_search_and_alternatives_payloads_use_language(auth_client, user, product_with_alerts):
    from content.models import Category

    category = Category.objects.create(slug="biscoitos", name="Biscoitos")
    product_with_alerts.categories.add(category)
    higher = make_product(name="Melhor", barcode="7891234567899", grade="a", nova=1, categories=[category])
    auth_client.put("/users/profile/", {"goal": "", "allergies": ["milk"], "restrictions": [], "avoid_additives": []}, format="json")
    auth_client.patch("/users/settings/", {"language": "en"}, format="json")

    compare = auth_client.get(f"/products/compare/?ids={product_with_alerts.id},{higher.id}").json()
    assert "Contains profile allergen: milk." in compare["results"][0]["for_you"]["reasons"]

    search = auth_client.get("/products/search/?q=Biscoito").json()
    assert "Contains profile allergen: milk." in search["results"][0]["for_you"]["reasons"]

    alternatives = auth_client.get(f"/products/{product_with_alerts.id}/alternatives/").json()
    assert alternatives["results"]
    # alternatives exclude allergy alerts, so no Portuguese/English reason leaks there
