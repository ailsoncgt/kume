"""Pure scoring engine: quality (universal), for_you (personal), safety.

No Django imports here; every function takes plain dicts so rules are easy to
table-test. Free-text reasons/alerts are available in pt-BR (default) and en.

Perfis v1 compatibility: profiles may use the legacy fields (`goal`,
`restrictions`, `allergies`, `avoid_additives`) or the typed quiz fields
(`goals`, `priorities`, `intolerances`, `preferences`). When quiz fields are
present they take over the legacy `goal`/`restrictions` mirrors (which are
derived only for old clients) so points are never doubled.
"""

from __future__ import annotations

from scoring.methodology import default_methodology

MESSAGES = {
    "additive_avoid": {
        "pt": "Contém aditivo a evitar: {code}.",
        "en": "Contains additive to avoid: {code}.",
    },
    "lactose": {
        "pt": "Contém lactose/leite (restrição do perfil).",
        "en": "Contains lactose/milk (profile restriction).",
    },
    "gluten": {
        "pt": "Contém glúten (restrição do perfil).",
        "en": "Contains gluten (profile restriction).",
    },
    "vegan": {
        "pt": "Não é vegano (restrição do perfil).",
        "en": "Not vegan (profile restriction).",
    },
    "vegetarian": {
        "pt": "Não é vegetariano (restrição do perfil).",
        "en": "Not vegetarian (profile restriction).",
    },
    "pescatarian": {
        "pt": "Não é pescetariano (restrição do perfil).",
        "en": "Not pescatarian (profile restriction).",
    },
    "halal": {
        "pt": "Não atende ao halal (restrição do perfil).",
        "en": "Not halal (profile restriction).",
    },
    "kosher": {
        "pt": "Não atende ao kosher (restrição do perfil).",
        "en": "Not kosher (profile restriction).",
    },
    "preference_conflict": {
        "pt": "Não atende à preferência: {item}.",
        "en": "Does not meet preference: {item}.",
    },
    "intolerance_present": {
        "pt": "Contém {item} (intolerância do perfil).",
        "en": "Contains {item} (profile intolerance).",
    },
    "intolerance_trace": {
        "pt": "Pode conter traços de {item} (intolerância do perfil).",
        "en": "May contain traces of {item} (profile intolerance).",
    },
    "protein_good": {
        "pt": "Boa fonte de proteína para o objetivo.",
        "en": "Good source of protein for the goal.",
    },
    "protein_good_general": {
        "pt": "Boa fonte de proteína.",
        "en": "Good source of protein.",
    },
    "protein_low": {
        "pt": "Baixo teor de proteína para o objetivo.",
        "en": "Low protein for the goal.",
    },
    "sugar_high": {
        "pt": "Alto teor de açúcar.",
        "en": "High sugar content.",
    },
    "sodium_high": {
        "pt": "Alto teor de sódio.",
        "en": "High sodium content.",
    },
    "calories_high": {
        "pt": "Alto valor calórico.",
        "en": "High calorie content.",
    },
    "nova4": {
        "pt": "Ultraprocessado (NOVA 4).",
        "en": "Ultra-processed (NOVA 4).",
    },
    "high_additives": {
        "pt": "Contém aditivos (prioridade do perfil).",
        "en": "Contains additives (profile priority).",
    },
    "allergy_present": {
        "pt": "Contém {allergy} (alergia do perfil).",
        "en": "Contains {allergy} (profile allergy).",
    },
    "allergy_trace": {
        "pt": "Pode conter traços de {allergy}.",
        "en": "May contain traces of {allergy}.",
    },
    "allergen_profile": {
        "pt": "Contém alérgeno do perfil: {allergy}.",
        "en": "Contains profile allergen: {allergy}.",
    },
    "allergen_trace": {
        "pt": "Pode conter traços de {allergy}.",
        "en": "May contain traces of {allergy}.",
    },
}

INTOLERANCE_LABELS = {
    "lactose": {"pt": "lactose", "en": "lactose"},
    "gluten": {"pt": "glúten", "en": "gluten"},
    "sulphites": {"pt": "sulfitos", "en": "sulphites"},
    "histamine": {"pt": "histamina", "en": "histamine"},
    "caffeine": {"pt": "cafeína", "en": "caffeine"},
    "fodmap": {"pt": "FODMAP", "en": "FODMAP"},
}

_QUIZ_KEYS = (
    "goals",
    "priorities",
    "behavior",
    "context",
    "intolerances",
    "preferences",
    "restrictions_none",
    "answers",
    "quiz_version",
)

# code -> (allergen names, ingredient text needles, additive codes)
_INTOLERANCE_RULES = {
    "lactose": (
        {"milk", "lactose"},
        ("milk", "leite", "lactose", "whey", "soro de leite", "casein", "caseína", "caseina"),
        set(),
    ),
    "gluten": (
        {"gluten", "wheat"},
        ("gluten", "glúten", "trigo", "wheat", "centeio", "cevada", "rye", "barley", "malte", "malt"),
        set(),
    ),
    "sulphites": (
        {"sulphites", "sulphur dioxide", "sulfitos", "sulfito"},
        (
            "sulfito",
            "sulfite",
            "sulphite",
            "sulphur dioxide",
            "dióxido de enxofre",
            "dioxido de enxofre",
            "e220",
            "e221",
            "e222",
            "e223",
            "e224",
            "e225",
            "e226",
            "e227",
            "e228",
        ),
        {"ins 220", "ins 221", "ins 222", "ins 223", "ins 224", "ins 225", "ins 226", "ins 227", "ins 228"},
    ),
    "histamine": (set(), ("histamina", "histamine"), set()),
    "caffeine": (
        set(),
        ("cafeína", "cafeina", "caffeine", "café", "coffee", "guaraná", "guarana", "chá preto", "chá verde"),
        set(),
    ),
    "fodmap": (set(), ("fodmap", "sorbitol", "manitol", "xilitol", "frutano", "galactano"), set()),
}


def _lang(language) -> str:
    return "en" if str(language or "").lower().startswith("en") else "pt"


def _t(key: str, language, **kwargs) -> str:
    return MESSAGES[key][_lang(language)].format(**kwargs)


def _label(table: dict, code: str, language) -> str:
    value = table.get(code) or {"pt": code, "en": code}
    return value[_lang(language)]


def _float(value):
    try:
        if value in (None, ""):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _lower_list(values) -> list[str]:
    result = []
    for value in values or []:
        text = str(value).strip().lower()
        if text and text not in result:
            result.append(text)
    return result


def _additive_list(values) -> list[str]:
    from catalog.codes import canonical_additive_code

    result = []
    for value in values or []:
        code = canonical_additive_code(value)
        if code and code not in result:
            result.append(code)
    return result


def _is_quiz_profile(profile: dict) -> bool:
    if not isinstance(profile, dict):
        return False
    if profile.get("quiz_version") or profile.get("answers"):
        return True
    return any(key in profile for key in _QUIZ_KEYS)


def _intolerance_presence(code: str, product_data: dict) -> str | None:
    """Return "ingredients", "traces" or None for an intolerance code."""
    rule = _INTOLERANCE_RULES.get(str(code or "").strip().lower())
    if rule is None:
        return None
    allergen_names, needles, additive_codes = rule
    allergens = set(_lower_list(product_data.get("allergens")))
    traces = set(_lower_list(product_data.get("traces")))
    text = str(product_data.get("ingredients_text") or "").lower()
    additives = set(_lower_list(product_data.get("additives"))) | {
        item.lower() for item in _additive_list(product_data.get("additives"))
    }
    if allergens & allergen_names:
        return "ingredients"
    if any(needle in text for needle in needles):
        return "ingredients"
    if additives & additive_codes:
        return "ingredients"
    if traces & allergen_names:
        return "traces"
    return None


def compute_quality(product_data: dict, methodology: dict | None = None) -> tuple[int | None, str]:
    methodology = methodology or default_methodology()
    weights = methodology.get("weights", {})
    attrs = product_data.get("attributes") if isinstance(product_data.get("attributes"), dict) else {}
    grade = str(attrs.get("nutriscore_grade") or product_data.get("nutriscore_grade") or "").strip().lower()
    grade_table = weights.get("nutriscore", {})
    if grade not in grade_table:
        return None, "unknown"
    score = float(grade_table[grade])
    nova = attrs.get("nova_group", product_data.get("nova_group"))
    nova_penalties = weights.get("nova_penalty", {})
    if nova is not None:
        score -= float(nova_penalties.get(str(nova), 0))
    additives = product_data.get("additives") or []
    additive_penalty = float(weights.get("additive_penalty", 0))
    max_penalty = float(weights.get("max_additive_penalty", 0))
    score -= min(len(additives) * additive_penalty, max_penalty)
    final = max(0, min(100, int(round(score))))
    if final >= 80:
        label = "excellent"
    elif final >= 60:
        label = "good"
    elif final >= 40:
        label = "regular"
    else:
        label = "poor"
    return final, label


def evaluate_safety(product_data: dict, profile: dict, language: str = "pt-BR") -> dict:
    allergies = _lower_list((profile or {}).get("allergies"))
    present = set(_lower_list(product_data.get("allergens")))
    traces = set(_lower_list(product_data.get("traces")))
    alerts: list[dict] = []
    for allergy in allergies:
        if allergy in present:
            alerts.append(
                {
                    "type": "allergy",
                    "code": allergy,
                    "severity": "high",
                    "present_in": "ingredients",
                    "message": _t("allergy_present", language, allergy=allergy),
                }
            )
        elif allergy in traces:
            alerts.append(
                {
                    "type": "allergy",
                    "code": allergy,
                    "severity": "medium",
                    "present_in": "traces",
                    "message": _t("allergy_trace", language, allergy=allergy),
                }
            )
    intolerances = _lower_list((profile or {}).get("intolerances"))
    for code in intolerances:
        presence = _intolerance_presence(code, product_data)
        if not presence:
            continue
        label = _label(INTOLERANCE_LABELS, code, language)
        alerts.append(
            {
                "type": "intolerance",
                "code": code,
                "severity": "medium" if presence == "ingredients" else "low",
                "present_in": presence,
                "message": _t(
                    "intolerance_present" if presence == "ingredients" else "intolerance_trace",
                    language,
                    item=label,
                ),
            }
        )
    avoid = _additive_list((profile or {}).get("avoid_additives"))
    product_additives = _additive_list(product_data.get("additives"))
    for code in avoid:
        if code in product_additives:
            alerts.append(
                {
                    "type": "additive",
                    "code": code,
                    "severity": "medium",
                    "present_in": "ingredients",
                    "message": _t("additive_avoid", language, code=code),
                }
            )
    if any(alert["severity"] == "high" for alert in alerts):
        status = "alert"
    elif alerts:
        status = "warning"
    else:
        status = "ok"
    return {"status": status, "alerts": alerts}


def evaluate_for_you(
    product_data: dict,
    profile: dict,
    methodology: dict | None = None,
    language: str = "pt-BR",
) -> dict:
    methodology = methodology or default_methodology()
    weights = methodology.get("weights", {})
    fy_weights = weights.get("for_you", {})
    profile = profile or {}
    quiz_mode = _is_quiz_profile(profile)
    percent = 100
    reasons: list[str] = []

    def add_reason(text: str) -> None:
        if text not in reasons:
            reasons.append(text)

    attrs = product_data.get("attributes") if isinstance(product_data.get("attributes"), dict) else {}
    nutrition = product_data.get("nutrition") if isinstance(product_data.get("nutrition"), dict) else {}
    ingredients_text = str(product_data.get("ingredients_text") or "").lower()
    allergens = set(_lower_list(product_data.get("allergens")))
    traces = set(_lower_list(product_data.get("traces")))
    product_additives = _additive_list(product_data.get("additives"))

    avoid = _additive_list(profile.get("avoid_additives"))
    additive_penalty = float(fy_weights.get("avoid_additive_penalty", 25))
    for code in avoid:
        if code in product_additives:
            percent -= additive_penalty
            add_reason(_t("additive_avoid", language, code=code))

    restriction_penalties = fy_weights.get("restriction_penalties", {})
    restriction_conflict = False

    def apply_restriction_penalty(key: str, default: float, reason: str) -> None:
        nonlocal percent, restriction_conflict
        percent -= float(restriction_penalties.get(key, default))
        restriction_conflict = True
        add_reason(reason)

    if not quiz_mode:
        restrictions = _lower_list(profile.get("restrictions"))
        if "lactose" in restrictions:
            if "milk" in allergens or "lactose" in ingredients_text or "leite" in ingredients_text:
                apply_restriction_penalty("lactose", 40, _t("lactose", language))
        if "gluten_free" in restrictions:
            if "gluten" in allergens or "gluten" in ingredients_text:
                apply_restriction_penalty("gluten_free", 40, _t("gluten", language))
        if "vegan" in restrictions and attrs.get("vegan") is False:
            apply_restriction_penalty("vegan", 50, _t("vegan", language))
        if "vegetarian" in restrictions and attrs.get("vegetarian") is False:
            apply_restriction_penalty("vegetarian", 40, _t("vegetarian", language))
    else:
        for code in _lower_list(profile.get("intolerances")):
            presence = _intolerance_presence(code, product_data)
            if not presence:
                continue
            penalty_key = "gluten_free" if code == "gluten" else code
            label = _label(INTOLERANCE_LABELS, code, language)
            message = _t(
                "intolerance_present" if presence == "ingredients" else "intolerance_trace",
                language,
                item=label,
            )
            apply_restriction_penalty(penalty_key, 40, message)
        for preference in _lower_list(profile.get("preferences")):
            conflict = False
            reason = _t("preference_conflict", language, item=preference)
            if preference == "vegan":
                conflict = attrs.get("vegan") is False
                reason = _t("vegan", language)
            elif preference == "vegetarian":
                conflict = attrs.get("vegetarian") is False
                reason = _t("vegetarian", language)
            elif preference == "pescatarian":
                conflict = attrs.get("pescatarian") is False
                reason = _t("pescatarian", language)
            elif preference == "gluten_free":
                conflict = _intolerance_presence("gluten", product_data) is not None
                reason = _t("gluten", language)
            elif preference == "lactose_free":
                conflict = _intolerance_presence("lactose", product_data) is not None
                reason = _t("lactose", language)
            elif preference == "halal":
                conflict = attrs.get("halal") is False
                reason = _t("halal", language)
            elif preference == "kosher":
                conflict = attrs.get("kosher") is False
                reason = _t("kosher", language)
            if conflict:
                apply_restriction_penalty(preference, 40, reason)

    protein = _float(nutrition.get("proteins_100g"))
    sugars = _float(nutrition.get("sugars_100g"))
    kcal = _float(nutrition.get("energy_kcal_100g"))
    goal_rules_by_name = fy_weights.get("goal", {}) if isinstance(fy_weights.get("goal"), dict) else {}

    def apply_goal_rules(goal_name: str) -> None:
        nonlocal percent
        goal_rules = goal_rules_by_name.get(goal_name, {})
        if goal_name == "muscle_gain":
            if protein is not None and protein >= float(goal_rules.get("protein_good", 10)):
                add_reason(_t("protein_good", language))
            elif protein is not None and protein < float(goal_rules.get("protein_low", 3)):
                percent -= float(goal_rules.get("low_protein_penalty", 10))
                add_reason(_t("protein_low", language))
            if sugars is not None and sugars > float(goal_rules.get("sugar_high", 15)):
                percent -= float(goal_rules.get("high_sugar_penalty", 10))
                add_reason(_t("sugar_high", language))
        elif goal_name == "weight_loss":
            if sugars is not None and sugars > float(goal_rules.get("sugar_high", 10)):
                percent -= float(goal_rules.get("high_sugar_penalty", 15))
                add_reason(_t("sugar_high", language))
            if kcal is not None and kcal > float(goal_rules.get("calories_high", 400)):
                percent -= float(goal_rules.get("high_calories_penalty", 15))
                add_reason(_t("calories_high", language))
            if protein is not None and protein >= float(goal_rules.get("protein_good", 8)):
                percent += float(goal_rules.get("protein_bonus", 5))
                add_reason(_t("protein_good_general", language))
        elif goal_name == "healthy_eating":
            if attrs.get("nova_group") == 4:
                percent -= float(goal_rules.get("nova4_penalty", 10))
                add_reason(_t("nova4", language))

    if quiz_mode:
        for goal_name in _lower_list(profile.get("goals")):
            apply_goal_rules(goal_name)
    else:
        goal = str(profile.get("goal") or "").strip().lower()
        if goal:
            apply_goal_rules(goal)

    if quiz_mode:
        priority_cfg = fy_weights.get("priorities", {}) if isinstance(fy_weights.get("priorities"), dict) else {}
        for priority in _lower_list(profile.get("priorities")):
            if priority == "protein":
                if protein is not None and protein >= float(priority_cfg.get("protein_good", 10)):
                    percent += float(priority_cfg.get("protein_bonus", 5))
                    add_reason(_t("protein_good_general", language))
                elif protein is not None and protein < float(priority_cfg.get("protein_low", 3)):
                    percent -= float(priority_cfg.get("protein_low_penalty", 5))
                    add_reason(_t("protein_low", language))
            elif priority == "added_sugar":
                if sugars is not None and sugars > float(priority_cfg.get("sugar_high", 10)):
                    percent -= float(priority_cfg.get("high_sugar_penalty", 15))
                    add_reason(_t("sugar_high", language))
            elif priority == "sodium":
                salt = _float(nutrition.get("salt_100g"))
                sodium = _float(nutrition.get("sodium_100g"))
                high_salt = salt is not None and salt > float(priority_cfg.get("salt_high", 1.5))
                high_sodium = sodium is not None and (
                    sodium > float(priority_cfg.get("sodium_high", 600))
                    or (0.6 < sodium <= 10)
                )
                if high_salt or high_sodium:
                    percent -= float(priority_cfg.get("high_sodium_penalty", 15))
                    add_reason(_t("sodium_high", language))
            elif priority == "additives":
                if product_additives:
                    penalty = min(
                        len(product_additives) * float(priority_cfg.get("additive_penalty", 5)),
                        float(priority_cfg.get("max_additive_penalty", 15)),
                    )
                    percent -= penalty
                    add_reason(_t("high_additives", language))
            elif priority == "processing":
                nova = attrs.get("nova_group", product_data.get("nova_group"))
                if str(nova) == "4":
                    percent -= float(priority_cfg.get("nova4_penalty", 10))
                    add_reason(_t("nova4", language))
            elif priority == "calories":
                if kcal is not None and kcal > float(priority_cfg.get("calories_high", 400)):
                    percent -= float(priority_cfg.get("high_calories_penalty", 10))
                    add_reason(_t("calories_high", language))

    allergies = _lower_list(profile.get("allergies"))
    allergy_hits = [allergy for allergy in allergies if allergy in allergens]
    for allergy in allergies:
        if allergy in allergens:
            add_reason(_t("allergen_profile", language, allergy=allergy))
        elif allergy in traces:
            add_reason(_t("allergen_trace", language, allergy=allergy))

    percent = max(0, min(100, int(round(percent))))
    thresholds = fy_weights.get("label_thresholds", {"compatible": 70, "moderate": 40})
    if allergy_hits or restriction_conflict:
        label = "avoid"
    elif percent >= float(thresholds.get("compatible", 70)):
        label = "compatible"
    elif percent >= float(thresholds.get("moderate", 40)):
        label = "moderate"
    else:
        label = "avoid"
    return {"percent": percent, "label": label, "reasons": reasons}
