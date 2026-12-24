import pytest

from core.exceptions import DomainError
from profiles import catalog as C
from profiles.engine import _ranking, calculate
from profiles.validators import validate_answers, validate_chosen_profile, validate_quiz_payload


def solve(answers, chosen=None, language="pt-BR"):
    canonical = validate_answers(answers)
    return calculate(canonical, chosen, language=language)


FULL_ANSWERS = {
    "goals": ["muscle_gain"],
    "behavior": "ingredients",
    "priorities": ["protein", "additives"],
    "restrictions": {"allergies": ["milk"], "intolerances": ["gluten"], "preferences": []},
    "context": "just_me",
}


# ---------------------------------------------------------------------------
# Validators
# ---------------------------------------------------------------------------


def test_validate_answers_canonicalizes_order_and_aliases():
    canonical = validate_answers(
        {
            "goals": ["muscle_gain", "blood_pressure", "muscle_gain"],
            "behavior": " Ingredients ",
            "priorities": ["additives", "protein", "additives"],
            "restrictions": {
                "allergies": ["Leite", "glúten", "sulfitos", "ovo"],
                "intolerances": ["Lactose", "glúten"],
                "preferences": ["sem glúten", "vegano"],
            },
            "context": "FAMILY_KIDS",
        }
    )
    # canonical option order: goals/goals, priorities/PRIORITY_ORDER
    assert canonical["goals"] == ["muscle_gain", "blood_pressure"]
    assert canonical["behavior"] == "ingredients"
    assert canonical["priorities"] == ["protein", "additives"]
    assert canonical["context"] == "family_kids"
    # restrictions: canonical order inside each group; same code resolved by priority
    assert canonical["restrictions"] == {
        "none": False,
        "allergies": ["milk", "eggs", "sulphites", "gluten"],
        "intolerances": ["lactose"],
        "preferences": ["vegan", "gluten_free"],
    }


def test_validate_answers_accepts_none_and_empty_blocks_as_skipped():
    canonical = validate_answers({})
    assert canonical == {"goals": None, "behavior": None, "priorities": None, "restrictions": None, "context": None}

    assert validate_answers({"restrictions": {}})["restrictions"] is None
    assert validate_answers({"restrictions": {"allergies": []}, "goals": []})["restrictions"] is None
    assert validate_answers({"restrictions": {"none": True}})["restrictions"] == {
        "none": True,
        "allergies": [],
        "intolerances": [],
        "preferences": [],
    }


def test_validate_answers_restriction_priority_dedupes_cross_group():
    canonical = validate_answers(
        {
            "restrictions": {
                "allergies": ["gluten"],
                "intolerances": ["gluten", "lactose"],
                "preferences": ["gluten_free", "lactose_free", "vegan"],
            }
        }
    )
    assert canonical["restrictions"]["allergies"] == ["gluten"]
    assert canonical["restrictions"]["intolerances"] == ["lactose"]
    assert canonical["restrictions"]["preferences"] == ["vegan", "gluten_free", "lactose_free"]


@pytest.mark.parametrize(
    "payload,error_field",
    [
        ({"goals": ["unknown"]}, "goals"),
        ({"goals": "muscle_gain"}, "goals"),
        ({"behavior": "bad"}, "behavior"),
        ({"priorities": ["nope"]}, "priorities"),
        ({"context": "bad"}, "context"),
        ({"restrictions": "milk"}, "restrictions"),
        ({"restrictions": {"bad_group": []}}, "restrictions"),
        ({"restrictions": {"allergies": ["unknown"]}}, "restrictions.allergies"),
        ({"restrictions": {"none": True, "allergies": ["milk"]}}, "restrictions"),
        ({"restrictions": {"none": False}}, "restrictions"),
        ({"unknown_field": []}, "answers"),
        ("not-a-dict", "answers"),
    ],
)
def test_validate_answers_rejects_invalid_payloads(payload, error_field):
    with pytest.raises(DomainError) as exc:
        validate_answers(payload)
    error = exc.value
    assert error.code == "INVALID_ANSWER"
    assert error.status_code == 400
    assert error.extras["errors"][error_field]


def test_validate_chosen_profile():
    assert validate_chosen_profile(None) is None
    assert validate_chosen_profile("") is None
    assert validate_chosen_profile(" Performance ") == "performance"
    with pytest.raises(DomainError) as exc:
        validate_chosen_profile("equilibrio")
    assert exc.value.code == "INVALID_ANSWER"
    assert "chosen_profile" in exc.value.extras["errors"]

    answers, chosen = validate_quiz_payload({"goals": ["muscle_gain"]}, "selective")
    assert answers["goals"] == ["muscle_gain"]
    assert chosen == "selective"


# ---------------------------------------------------------------------------
# Engine — core rules
# ---------------------------------------------------------------------------


def test_case_full_performance_profile():
    result = solve(FULL_ANSWERS)
    assert result["version"] == "perfis-v1"
    assert result["status"] == "complete"
    assert result["primary"] == "performance"
    assert result["primary_source"] == "calculated"
    assert result["calculated_primary"] == "performance"
    assert result["secondary"] == "investigator"
    assert result["show_composition"] is True
    assert result["composition"][:3] == [
        {"profile": "performance", "points": 7, "percent": 54},
        {"profile": "investigator", "points": 4, "percent": 31},
        {"profile": "selective", "points": 2, "percent": 15},
    ]
    assert sum(item["percent"] for item in result["composition"]) == 100
    assert result["reasons"] == [
        {"question": "goals", "answer": "muscle_gain", "profile": "performance", "points": 6},
        {"question": "behavior", "answer": "ingredients", "profile": "investigator", "points": 3},
        {"question": "priorities", "answer": "protein", "profile": "performance", "points": 1},
        {"question": "priorities", "answer": "additives", "profile": "investigator", "points": 1},
        {"question": "restrictions", "answer": "2", "profile": "selective", "points": 2},
    ]
    assert result["highlights"] == [
        {"slot": "main", "text": "Ganho de massa", "source": "goals:muscle_gain"},
        {"slot": "priority", "text": "Atenção às proteínas", "source": "priorities:protein"},
        {"slot": "secondary", "text": "+ O Investigador", "source": "secondary:investigator"},
    ]
    plan = result["plan"]
    assert [card["type"] for card in plan] == ["highlight", "alert", "swaps"]
    assert plan[0] == {
        "type": "highlight",
        "title": "Proteína em destaque",
        "text": "Em cada scan, mostramos primeiro proteínas e aditivos.",
    }
    assert plan[1] == {
        "type": "alert",
        "title": "Alerta automático: leite e glúten",
        "text": "Avisamos sempre que um produto contiver leite ou glúten.",
    }
    assert plan[2] == {
        "type": "swaps",
        "title": "Trocas para o seu objetivo",
        "text": "Alternativas melhores para ganho de massa.",
    }
    assert result["mission"] == {
        "text": "Encontrar boas fontes de proteína, com nota alta, para a sua rotina.",
        "metric": "protein_per_scan",
        "metric_label": "Proteína por scan",
    }
    assert result["message"] == (
        "Você busca mais do que comer bem: quer escolhas que contribuam para seus resultados. "
        "Priorizamos proteína e composição alinhadas aos seus objetivos. "
        "E, como você gosta de entender o rótulo, explicamos cada aditivo em detalhes."
    )
    assert result["confidence"] == {
        "answered": 5,
        "total": 5,
        "label": "Análise baseada em 5 de 5 respostas · Perfis v1",
    }
    assert result["share"] == {
        "name": "O Performance",
        "secondary": "O Investigador",
        "highlights": ["Ganho de massa", "Atenção às proteínas", "+ O Investigador"],
        "mascot": "performance",
    }


def test_case_secondary_threshold_exact_and_below():
    exact = solve({"goals": ["muscle_gain"], "context": "partner"})
    assert exact["primary"] == "performance"
    assert exact["secondary"] == "protector"  # 2/8 = 25% exactly

    below = solve({"goals": ["muscle_gain"], "context": "partner", "priorities": ["added_sugar", "sodium"]})
    assert below["primary"] == "performance"
    assert below["secondary"] is None  # each other profile has 20%
    assert below["composition"][0]["percent"] == 60
    assert below["reasons"][0]["answer"] == "muscle_gain"


def test_case_largest_remainder_ties_use_ranking_order():
    result = solve({"priorities": ["protein", "additives"], "restrictions": {"allergies": ["milk"]}})
    # 1 point each (total 3 pts), ranking: selective, performance, investigator
    assert result["status"] == "complete"
    assert result["primary"] == "selective"
    assert result["composition"][:3] == [
        {"profile": "selective", "points": 1, "percent": 34},
        {"profile": "performance", "points": 1, "percent": 33},
        {"profile": "investigator", "points": 1, "percent": 33},
    ]
    assert sum(item["percent"] for item in result["composition"]) == 100


def test_case_ranking_uses_p1_points_then_fixed_order():
    zero = {profile_id: 0 for profile_id in C.PROFILE_IDS}
    units = dict(zero, protector=2 * C.UNIT, selective=2 * C.UNIT)
    p1_units = dict(zero, selective=C.UNIT)
    assert _ranking(units, p1_units)[:2] == ["selective", "protector"]
    # Same units and same P1 -> fixed order (protector before selective).
    assert _ranking(units, zero)[:2] == ["protector", "selective"]


def test_case_behavior_nutritionist_without_goals_is_transformer():
    result = solve({"behavior": "nutritionist"})
    assert result["status"] == "complete"
    assert result["primary"] == "transformer"
    assert result["secondary"] is None
    assert result["reasons"] == [
        {"question": "behavior", "answer": "nutritionist", "profile": "transformer", "points": 3}
    ]
    assert result["highlights"][0] == {
        "slot": "main",
        "text": "Com nutricionista",
        "source": "behavior:nutritionist",
    }


def test_case_behavior_nutritionist_uses_p1_leader_and_tie_order():
    result = solve({"goals": ["lose_weight", "muscle_gain"], "behavior": "nutritionist"})
    # P1 tie: performance comes before transformer in fixed order.
    assert result["primary"] == "performance"
    assert result["secondary"] == "transformer"
    assert result["reasons"][:2] == [
        {"question": "goals", "answer": "lose_weight", "profile": "transformer", "points": 3},
        {"question": "goals", "answer": "muscle_gain", "profile": "performance", "points": 3},
    ]
    assert result["reasons"][2] == {
        "question": "behavior",
        "answer": "nutritionist",
        "profile": "performance",
        "points": 3,
    }


def test_case_restrictions_cap_points_alert_more_than_three_and_no_resource():
    result = solve(
        {
            "goals": ["muscle_gain"],
            "restrictions": {
                "allergies": ["milk", "eggs"],
                "intolerances": ["gluten"],
                "preferences": ["vegan"],
            },
        }
    )
    assert result["primary"] == "performance"
    assert result["secondary"] == "selective"  # 2/8 = 25%
    restrictions_reason = [item for item in result["reasons"] if item["question"] == "restrictions"]
    assert restrictions_reason == [
        {"question": "restrictions", "answer": "2", "profile": "selective", "points": 2}
    ]
    cards = {card["type"]: card for card in result["plan"]}
    assert "resource" not in cards
    assert cards["alert"] == {
        "type": "alert",
        "title": "Alerta automático: leite, ovos e mais 2",
        "text": "Avisamos sempre que um produto contiver leite, ovos, glúten ou vegano.",
    }


def test_case_no_restrictions_shows_resource_card():
    result = solve({"goals": ["less_ultra_processed"], "context": "family_kids"})
    assert result["primary"] == "protector"
    assert result["secondary"] == "conscious"
    cards = {card["type"]: card for card in result["plan"]}
    assert cards["resource"] == {
        "type": "resource",
        "title": "Perfis da família",
        "text": "Adicione perfis da família e veja a compatibilidade de cada produto para cada pessoa.",
    }
    assert "alert" not in cards
    assert result["highlights"] == [
        {"slot": "main", "text": "Família com crianças", "source": "context:family_kids"},
        {"slot": "priority", "text": "Menos ultraprocessados", "source": "goals:less_ultra_processed"},
        {"slot": "secondary", "text": "+ O Consciente", "source": "secondary:conscious"},
    ]


def test_case_restrictions_none_is_answered_and_no_resource_alert():
    result = solve({"goals": ["muscle_gain"], "restrictions": {"none": True}})
    assert result["primary"] == "performance"
    assert result["confidence"]["answered"] == 2
    cards = {card["type"]: card for card in result["plan"]}
    assert "resource" in cards
    assert "alert" not in cards
    assert all(item["question"] != "restrictions" for item in result["reasons"])


def test_case_selective_mission_variants():
    diabetes = solve({"goals": ["diabetes"]})
    assert diabetes["primary"] == "selective"
    assert diabetes["mission"]["text"] == "Achar opções com menos açúcar adicionado, sem complicação."

    pressure = solve({"goals": ["blood_pressure"]})
    assert pressure["mission"]["text"] == "Achar opções com menos sódio no dia a dia."

    both = solve({"goals": ["blood_pressure", "diabetes"]})
    assert both["mission"]["text"] == "Achar opções com menos sódio e menos açúcar adicionado no dia a dia."

    find_fast = solve({"goals": ["find_fast", "diabetes"]})
    assert find_fast["mission"]["text"] == "Achar rápido os produtos que combinam com as suas restrições."

    default = solve({"goals": ["find_fast"]})
    assert default["mission"]["metric"] == "compatible_saved"


def test_case_highlight_theme_not_repeated_and_default_fallback():
    result = solve({"goals": ["diabetes"], "priorities": ["added_sugar"]})
    assert result["primary"] == "selective"
    assert result["secondary"] == "conscious"
    texts = [item["text"] for item in result["highlights"]]
    assert texts == ["Menos açúcar", "Só o que combina", "+ O Consciente"]
    assert result["highlights"][1] == {
        "slot": "priority",
        "text": "Só o que combina",
        "source": "default:selective",
    }
    assert "De olho no açúcar" not in texts


def test_case_plan_highlight_priorities_linked_first_limited_to_three():
    result = solve(
        {
            "behavior": "ingredients",
            "priorities": ["added_sugar", "sodium", "additives", "processing"],
        }
    )
    assert result["primary"] == "investigator"
    assert result["plan"][0] == {
        "type": "highlight",
        "title": "Aditivos em destaque",
        "text": "Em cada scan, mostramos primeiro aditivos, processamento e açúcar.",
    }
    assert result["plan"][1]["type"] == "resource"
    assert result["highlights"] == [
        {"slot": "main", "text": "Lê cada rótulo", "source": "behavior:ingredients"},
        {"slot": "priority", "text": "Atenção aos aditivos", "source": "priorities:additives"},
        {"slot": "secondary", "text": "De olho no açúcar", "source": "priorities:added_sugar"},
    ]


def test_case_incomplete_zero_and_low_signal_ignore_chosen_profile():
    empty = solve({"restrictions": {"none": True}}, chosen="performance")
    assert empty["status"] == "incomplete"
    assert empty["primary"] == "conscious"
    assert empty["primary_source"] == "calculated"
    assert empty["calculated_primary"] == "conscious"
    assert empty["secondary"] is None
    assert empty["show_composition"] is False
    assert all(item["points"] == 0 and item["percent"] == 0 for item in empty["composition"])
    assert len(empty["composition"]) == 6
    assert empty["plan"] == []
    assert empty["highlights"] == [{"slot": "main", "text": "Equilíbrio", "source": "default:conscious"}]
    assert empty["confidence"]["answered"] == 1
    assert empty["share"] == {
        "name": "O Consciente",
        "secondary": None,
        "highlights": ["Equilíbrio"],
        "mascot": "conscious",
    }
    assert "Ainda sabemos pouco" in empty["message"]

    low = solve({"priorities": ["protein"]}, chosen="performance")
    assert low["status"] == "incomplete"
    assert low["primary"] == "conscious"
    assert low["reasons"] == [
        {"question": "priorities", "answer": "protein", "profile": "performance", "points": 2}
    ]
    # Composition is still computed for audit; the app hides it via show_composition.
    assert low["composition"][0] == {"profile": "performance", "points": 2, "percent": 100}
    assert low["plan"] == []

    skipped = solve({})
    assert skipped["status"] == "incomplete"
    assert skipped["confidence"]["answered"] == 0
    assert all(item["points"] == 0 for item in skipped["composition"])


def test_case_chosen_profile_override():
    result = solve(FULL_ANSWERS, chosen="transformer")
    assert result["primary"] == "transformer"
    assert result["primary_source"] == "chosen"
    assert result["calculated_primary"] == "performance"
    assert result["secondary"] == "performance"
    assert result["composition"][0]["profile"] == "performance"
    assert result["highlights"][0] == {
        "slot": "main",
        "text": "Passo a passo",
        "source": "default:transformer",
    }
    assert result["share"]["name"] == "O Transformador"
    assert result["share"]["secondary"] == "O Performance"
    assert result["mission"]["metric"] == "swaps_per_week"

    same = solve(FULL_ANSWERS, chosen="performance")
    assert same["primary"] == "performance"
    assert same["primary_source"] == "calculated"
    assert same["calculated_primary"] == "performance"


def test_case_english_localization():
    result = solve(FULL_ANSWERS, language="en")
    assert result["primary"] == "performance"
    assert result["confidence"]["label"] == "Analysis based on 5 of 5 answers · Profiles v1"
    assert result["highlights"] == [
        {"slot": "main", "text": "Muscle gain", "source": "goals:muscle_gain"},
        {"slot": "priority", "text": "Focus on protein", "source": "priorities:protein"},
        {"slot": "secondary", "text": "+ The Investigator", "source": "secondary:investigator"},
    ]
    assert result["plan"][0] == {
        "type": "highlight",
        "title": "Protein in focus",
        "text": "In every scan, we show protein and additives first.",
    }
    assert result["plan"][1] == {
        "type": "alert",
        "title": "Automatic alert: milk and gluten",
        "text": "We always warn when a product contains milk or gluten.",
    }
    assert result["share"] == {
        "name": "The Performance",
        "secondary": "The Investigator",
        "highlights": ["Muscle gain", "Focus on protein", "+ The Investigator"],
        "mascot": "performance",
    }
    assert result["mission"]["metric_label"] == "Protein per scan"
    assert "protein" in result["message"].lower()
    assert "Analysis" not in result["message"]  # message is copy, confidence carries version label
