"""Validation/normalization for Perfis v1 answers.

All invalid inputs raise `DomainError` with code `INVALID_ANSWER` and a field
map in `errors`.
"""

from __future__ import annotations

from core.exceptions import DomainError
from profiles.catalog import (
    BEHAVIORS,
    CONTEXTS,
    GOALS,
    PRIORITIES,
    PROFILE_IDS,
    QUESTION_ORDER,
    RESTRICTION_CODES,
    RESTRICTION_GROUPS,
    RESTRICTION_LOOKUP,
    normalized_goals,
    normalized_priorities,
)


def invalid_answers(errors: dict) -> DomainError:
    return DomainError(
        "Resposta inválida no quiz de perfil.",
        code="INVALID_ANSWER",
        status_code=400,
        extras={"errors": errors},
    )


def _validate_multi(raw, field: str, allowed_order: list[str], errors: dict, normalizer):
    if raw is None:
        return None
    if not isinstance(raw, list):
        errors[field] = ["Lista de opções esperada."]
        return None
    if not raw:
        return None
    invalid = []
    seen = []
    for item in raw:
        if not isinstance(item, str):
            invalid.append(str(item))
            continue
        value = item.strip().lower()
        if value not in allowed_order:
            invalid.append(item)
            continue
        if value not in seen:
            seen.append(value)
    if invalid:
        errors[field] = [f"Opção inválida: {item!r}." for item in invalid]
        return None
    return normalizer(seen)


def _validate_single(raw, field: str, allowed, errors: dict):
    if raw is None:
        return None
    if not isinstance(raw, str):
        errors[field] = ["Texto esperado."]
        return None
    value = raw.strip().lower()
    if value == "":
        return None
    if value not in allowed:
        errors[field] = [f"Opção inválida: {raw!r}."]
        return None
    return value


def _validate_restrictions(raw, errors: dict):
    if raw is None:
        return None
    if not isinstance(raw, dict):
        errors["restrictions"] = ["Objeto esperado."]
        return None
    allowed_keys = set(RESTRICTION_GROUPS) | {"none"}
    unknown = [key for key in raw.keys() if key not in allowed_keys]
    if unknown:
        errors["restrictions"] = [f"Chave inválida: {key!r}." for key in unknown]
        return None
    none_value = raw.get("none", False)
    if "none" in raw and not isinstance(none_value, bool):
        errors["restrictions.none"] = ["Booleano esperado."]
        return None

    lists: dict[str, list[str]] = {}
    has_any_item = False
    for group in RESTRICTION_GROUPS:
        raw_list = raw.get(group)
        if raw_list is None:
            lists[group] = []
            continue
        if not isinstance(raw_list, list):
            errors[f"restrictions.{group}"] = ["Lista de opções esperada."]
            continue
        invalid = []
        normalized = []
        lookup = RESTRICTION_LOOKUP[group]
        for item in raw_list:
            if not isinstance(item, str):
                invalid.append(str(item))
                continue
            key = " ".join(item.strip().lower().replace("_", " ").replace("-", " ").split())
            # accept original canonical ids too (underscores/hyphens)
            code = lookup.get(key) or lookup.get(" ".join(item.strip().lower().split()))
            if code is None:
                # try the raw canonical value (e.g. gluten_free)
                raw_code = item.strip().lower()
                code = raw_code if raw_code in RESTRICTION_CODES[group] else None
            if code is None:
                invalid.append(item)
                continue
            if code not in normalized:
                normalized.append(code)
        if invalid:
            errors[f"restrictions.{group}"] = [f"Opção inválida: {item!r}." for item in invalid]
        lists[group] = normalized
        has_any_item = has_any_item or bool(normalized)

    if errors:
        return None
    if none_value and has_any_item:
        errors["restrictions"] = ["Use none: true sozinho ou liste as restrições, não ambos."]
        return None
    if "none" in raw and not none_value and not has_any_item:
        errors["restrictions"] = ["Informe ao menos uma restrição ou use none: true."]
        return None
    if none_value:
        return {"none": True, "allergies": [], "intolerances": [], "preferences": []}
    if not has_any_item:
        return None

    # Same code in multiple groups: the higher-priority group wins
    # (allergies > intolerances > preferences), matching the safety priority.
    taken: set[str] = set()
    canonical_lists: dict[str, list[str]] = {}
    for group in RESTRICTION_GROUPS:
        kept = []
        for code in RESTRICTION_CODES[group]:
            if code in lists[group] and code not in taken:
                kept.append(code)
                taken.add(code)
        canonical_lists[group] = kept
    if not any(canonical_lists.values()):
        return None
    return {"none": False, **canonical_lists}


def validate_answers(raw_answers) -> dict:
    """Return canonical answers with all five keys (None = skipped)."""
    if raw_answers is None:
        raw_answers = {}
    if not isinstance(raw_answers, dict):
        raise invalid_answers({"answers": ["Objeto esperado."]})
    errors: dict = {}
    unknown = [key for key in raw_answers.keys() if key not in QUESTION_ORDER]
    if unknown:
        errors["answers"] = [f"Pergunta inválida: {key!r}." for key in unknown]

    goals = _validate_multi(raw_answers.get("goals"), "goals", list(GOALS.keys()), errors, normalized_goals)
    behavior = _validate_single(raw_answers.get("behavior"), "behavior", BEHAVIORS, errors)
    priorities = _validate_multi(
        raw_answers.get("priorities"), "priorities", list(PRIORITIES.keys()), errors, normalized_priorities
    )
    restrictions = _validate_restrictions(raw_answers.get("restrictions"), errors)
    context = _validate_single(raw_answers.get("context"), "context", CONTEXTS, errors)

    if errors:
        raise invalid_answers(errors)
    return {
        "goals": goals,
        "behavior": behavior,
        "priorities": priorities,
        "restrictions": restrictions,
        "context": context,
    }


def validate_chosen_profile(raw) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise invalid_answers({"chosen_profile": ["Texto esperado."]})
    value = raw.strip().lower()
    if value == "":
        return None
    if value not in PROFILE_IDS:
        raise invalid_answers({"chosen_profile": [f"Perfil inválido: {raw!r}."]})
    return value


def validate_quiz_payload(raw_answers, raw_chosen_profile=None) -> tuple[dict, str | None]:
    return validate_answers(raw_answers), validate_chosen_profile(raw_chosen_profile)
