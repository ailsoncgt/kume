from __future__ import annotations

from django.utils import timezone

from scoring.engine import compute_quality, evaluate_for_you, evaluate_safety
from scoring.methodology import get_active_methodology
from scoring.models import ProductScore


def product_data(product) -> dict:
    """Build the canonical scoring input dict from a Product instance or dict."""
    if isinstance(product, dict):
        return product
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    additives = [item.code for item in product.additives.all()]
    return {
        "id": str(product.id),
        "name": product.name,
        "attributes": attrs,
        "additives": additives,
        "allergens": product.allergens_present if isinstance(product.allergens_present, list) else [],
        "traces": product.traces if isinstance(product.traces, list) else [],
        "ingredients_text": product.ingredients_text,
        "nutrition": product.nutrition if isinstance(product.nutrition, dict) else {},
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


def _list(value) -> list:
    return list(value) if isinstance(value, (list, tuple)) else []


def _is_quiz_dict(raw: dict) -> bool:
    if not isinstance(raw, dict):
        return False
    if raw.get("quiz_version") or raw.get("answers"):
        return True
    return any(key in raw for key in _QUIZ_KEYS)


def _quiz_profile_dict(raw: dict, *, allergies, avoid_additives) -> dict:
    answers = raw.get("answers") if isinstance(raw.get("answers"), dict) else {}
    restrictions = answers.get("restrictions") if isinstance(answers.get("restrictions"), dict) else {}

    def pick(field: str, *, from_restrictions: bool = False):
        if field in raw and raw.get(field) is not None:
            return _list(raw.get(field))
        source = restrictions if from_restrictions else answers
        return _list(source.get(field))

    return {
        "goal": "",
        "restrictions": [],
        "allergies": list(allergies),
        "avoid_additives": list(avoid_additives),
        "goals": pick("goals"),
        "priorities": pick("priorities"),
        "behavior": raw.get("behavior") or answers.get("behavior") or "",
        "context": raw.get("context") or answers.get("context") or "",
        "intolerances": pick("intolerances", from_restrictions=True),
        "preferences": pick("preferences", from_restrictions=True),
        "restrictions_none": (
            bool(raw.get("restrictions_none"))
            if "restrictions_none" in raw
            else bool(restrictions.get("none"))
        ),
        "quiz_version": raw.get("quiz_version") or "",
    }


def _model_quiz_mode(profile) -> bool:
    if getattr(profile, "quiz_version", "") or getattr(profile, "answers", None):
        return True
    for key in ("goals", "priorities", "behavior", "context", "intolerances", "preferences"):
        if getattr(profile, key, None):
            return True
    return bool(getattr(profile, "restrictions_none", False))


def normalize_profile_dict(profile) -> dict:
    if profile is None:
        return {"goal": "", "restrictions": [], "allergies": [], "avoid_additives": []}
    if isinstance(profile, dict):
        raw = profile
        base = {
            "goal": raw.get("goal") or "",
            "restrictions": list(raw.get("restrictions") or []),
            "allergies": list(raw.get("allergies") or []),
            "avoid_additives": list(raw.get("avoid_additives") or []),
        }
        if not _is_quiz_dict(raw):
            return base
        answers = raw.get("answers") if isinstance(raw.get("answers"), dict) else {}
        restrictions = answers.get("restrictions") if isinstance(answers.get("restrictions"), dict) else {}
        allergies = base["allergies"] if "allergies" in raw else _list(restrictions.get("allergies"))
        return _quiz_profile_dict(raw, allergies=allergies, avoid_additives=base["avoid_additives"])
    if _model_quiz_mode(profile):
        return {
            "goal": "",
            "restrictions": [],
            "allergies": list(getattr(profile, "allergies", []) or []),
            "avoid_additives": list(getattr(profile, "avoid_additives", []) or []),
            "goals": _list(getattr(profile, "goals", [])),
            "priorities": _list(getattr(profile, "priorities", [])),
            "behavior": getattr(profile, "behavior", "") or "",
            "context": getattr(profile, "context", "") or "",
            "intolerances": _list(getattr(profile, "intolerances", [])),
            "preferences": _list(getattr(profile, "preferences", [])),
            "restrictions_none": bool(getattr(profile, "restrictions_none", False)),
            "quiz_version": getattr(profile, "quiz_version", "") or "",
        }
    return {
        "goal": getattr(profile, "goal", "") or "",
        "restrictions": list(getattr(profile, "restrictions", []) or []),
        "allergies": list(getattr(profile, "allergies", []) or []),
        "avoid_additives": list(getattr(profile, "avoid_additives", []) or []),
    }


def get_user_profile_dict(user) -> dict:
    from accounts.services import get_or_create_profile

    return normalize_profile_dict(get_or_create_profile(user))


def compute_and_store_quality(product, methodology: dict | None = None) -> ProductScore:
    methodology = methodology or get_active_methodology()
    score, label = compute_quality(product_data(product), methodology)
    obj, _ = ProductScore.objects.update_or_create(
        product=product,
        defaults={
            "quality_score": score,
            "quality_label": label,
            "scoring_version": methodology.get("version", "v1"),
            "computed_at": timezone.now(),
        },
    )
    return obj


def get_quality_payload(product) -> dict:
    score = getattr(product, "score", None)
    if score is None:
        score = compute_and_store_quality(product)
    return {"score": score.quality_score, "label": score.quality_label}


def get_scoring_version(product, methodology: dict | None = None) -> str:
    score = getattr(product, "score", None)
    if score is not None:
        return score.scoring_version
    return (methodology or get_active_methodology()).get("version", "v1")


def normalize_language(language) -> str:
    return "en" if str(language or "").lower().startswith("en") else "pt-BR"


def get_user_language(user) -> str:
    language = None
    try:
        language = user.settings.language
    except Exception:
        language = getattr(user, "language", "pt-BR")
    return normalize_language(language)


def evaluate_product(product, profile, methodology: dict | None = None, language: str = "pt-BR") -> dict:
    methodology = methodology or get_active_methodology()
    data = product_data(product)
    profile_dict = normalize_profile_dict(profile)
    return {
        "for_you": evaluate_for_you(data, profile_dict, methodology, language=language),
        "safety": evaluate_safety(data, profile_dict, language=language),
        "scoring_version": methodology.get("version", "v1"),
    }


def evaluate_product_for_user(product, user, methodology: dict | None = None) -> dict:
    return evaluate_product(product, get_user_profile_dict(user), methodology, language=get_user_language(user))


def evaluate_product_for_profile(
    product, profile: dict, methodology: dict | None = None, language: str = "pt-BR"
) -> dict:
    return evaluate_product(product, profile, methodology, language=language)
