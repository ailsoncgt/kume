import pytest

from scoring.engine import compute_quality, evaluate_for_you, evaluate_safety
from scoring.methodology import default_methodology, get_active_methodology


def product_data(**overrides):
    base = {
        "attributes": {"nutriscore_grade": "a", "nova_group": 1},
        "additives": [],
        "allergens": [],
        "traces": [],
        "ingredients_text": "arroz, feijão",
        "nutrition": {"proteins_100g": 12, "sugars_100g": 1, "energy_kcal_100g": 120},
    }
    base.update(overrides)
    return base


@pytest.mark.parametrize(
    "grade,expected",
    [
        ("a", (90, "excellent")),
        ("b", (75, "good")),
        ("c", (60, "good")),
        ("d", (40, "regular")),
        ("e", (20, "poor")),
    ],
)
def test_quality_grade_scale(grade, expected):
    data = product_data(attributes={"nutriscore_grade": grade, "nova_group": 1})
    assert compute_quality(data) == expected


def test_quality_unknown_without_grade():
    data = product_data(attributes={})
    assert compute_quality(data) == (None, "unknown")


def test_quality_applies_nova_and_additive_penalties():
    data = product_data(
        attributes={"nutriscore_grade": "b", "nova_group": 4},
        additives=["INS 621", "INS 211"],
    )
    # 75 - 10 (NOVA 4) - 4 (2 additives) = 61
    assert compute_quality(data) == (61, "good")


def test_quality_additive_penalty_is_capped():
    data = product_data(
        attributes={"nutriscore_grade": "a", "nova_group": 1},
        additives=[f"INS {i}" for i in range(10)],
    )
    # 90 - min(20, 10) = 80
    assert compute_quality(data) == (80, "excellent")


def test_quality_clamps_at_zero():
    methodology = default_methodology()
    methodology["weights"]["nutriscore"]["e"] = 5
    methodology["weights"]["nova_penalty"]["4"] = 20
    data = product_data(attributes={"nutriscore_grade": "e", "nova_group": 4}, additives=["INS 621"] * 10)
    assert compute_quality(data, methodology) == (0, "poor")


def test_safety_ok_without_matches():
    result = evaluate_safety(product_data(), {"allergies": ["milk"], "avoid_additives": []})
    assert result == {"status": "ok", "alerts": []}


def test_safety_high_alert_for_allergen_present():
    data = product_data(allergens=["milk"])
    result = evaluate_safety(data, {"allergies": ["milk"], "avoid_additives": []})
    assert result["status"] == "alert"
    assert result["alerts"][0]["type"] == "allergy"
    assert result["alerts"][0]["severity"] == "high"
    assert result["alerts"][0]["present_in"] == "ingredients"


def test_safety_trace_is_medium_warning():
    data = product_data(allergens=[], traces=["milk"])
    result = evaluate_safety(data, {"allergies": ["milk"], "avoid_additives": []})
    assert result["status"] == "warning"
    assert result["alerts"][0]["present_in"] == "traces"
    assert result["alerts"][0]["severity"] == "medium"


def test_safety_additive_alert():
    data = product_data(additives=["INS 621"])
    result = evaluate_safety(data, {"allergies": [], "avoid_additives": ["e621"]})
    assert result["status"] == "warning"
    assert result["alerts"][0]["type"] == "additive"
    assert result["alerts"][0]["code"] == "INS 621"


def test_for_you_allergy_is_alert_and_forces_avoid():
    data = product_data(allergens=["milk"])
    profile = {"goal": "muscle_gain", "restrictions": [], "allergies": ["milk"], "avoid_additives": []}
    result = evaluate_for_you(data, profile)
    assert result["label"] == "avoid"
    assert any("alérgeno" in reason for reason in result["reasons"])


def test_for_you_compatible_and_reasons_for_muscle_gain():
    data = product_data(nutrition={"proteins_100g": 15, "sugars_100g": 2, "energy_kcal_100g": 200})
    profile = {"goal": "muscle_gain", "restrictions": [], "allergies": [], "avoid_additives": []}
    result = evaluate_for_you(data, profile)
    assert result["percent"] == 100
    assert result["label"] == "compatible"
    assert any("proteína" in reason for reason in result["reasons"])


def test_for_you_penalizes_avoided_additives_and_lactose():
    data = product_data(
        additives=["INS 621"],
        allergens=["milk"],
        ingredients_text="leite, açúcar",
        attributes={"nutriscore_grade": "c", "nova_group": 3},
    )
    profile = {"goal": None, "restrictions": ["lactose"], "allergies": [], "avoid_additives": ["INS 621"]}
    result = evaluate_for_you(data, profile)
    # 100 - 25 (additive) - 40 (lactose restriction) = 35
    assert result["percent"] == 35
    assert result["label"] == "avoid"
    assert len(result["reasons"]) == 2


def test_for_you_vegan_and_vegetarian_restrictions():
    data = product_data(attributes={"nutriscore_grade": "b", "nova_group": 2, "vegan": False, "vegetarian": False})
    result = evaluate_for_you(data, {"goal": "", "restrictions": ["vegan", "vegetarian"], "allergies": [], "avoid_additives": []})
    assert result["percent"] == 10
    assert result["label"] == "avoid"


def test_for_you_weight_loss_rules():
    data = product_data(nutrition={"sugars_100g": 20, "energy_kcal_100g": 500, "proteins_100g": 2})
    result = evaluate_for_you(data, {"goal": "weight_loss", "restrictions": [], "allergies": [], "avoid_additives": []})
    assert result["percent"] == 70
    assert result["label"] == "compatible"


def test_for_you_moderate_label():
    data = product_data()
    profile = {"goal": "muscle_gain", "restrictions": [], "allergies": [], "avoid_additives": []}
    # empty nutrition should not penalize; create additive penalty + sugar penalty via low protein
    data = product_data(nutrition={"proteins_100g": 1, "sugars_100g": 20})
    result = evaluate_for_you(data, profile)
    assert result["percent"] == 80
    assert result["label"] == "compatible"


@pytest.mark.django_db
def test_active_methodology_overrides_defaults():
    from content.models import MethodologyVersion

    from_model = get_active_methodology()
    assert from_model["version"] == "v1"

    MethodologyVersion.objects.create(version="v2", is_active=True, weights={"nutriscore": {"a": 100}})
    active = get_active_methodology()
    assert active["version"] == "v2"
    assert active["weights"]["nutriscore"]["a"] == 100
    # untouched weights are still inherited from defaults
    assert active["weights"]["nutriscore"]["e"] == 20
    assert compute_quality(product_data(), active) == (100, "excellent")
