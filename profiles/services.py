from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from core.services import emit_event
from profiles import catalog as C
from profiles import engine
from profiles.models import ProfileIdentity
from profiles.validators import validate_quiz_payload

LEGACY_GOAL_MAP = {
    "muscle_gain": "muscle_gain",
    "lose_weight": "weight_loss",
    "less_ultra_processed": "healthy_eating",
    "new_habits": "healthy_eating",
}
LEGACY_RESTRICTION_MAP = {
    "lactose": "lactose",
    "gluten": "gluten_free",
    "gluten_free": "gluten_free",
    "lactose_free": "lactose",
    "vegan": "vegan",
    "vegetarian": "vegetarian",
}


def resolve_language(request=None, body=None, user=None) -> str:
    """Body `language` > user setting > Accept-Language > pt-BR."""
    if isinstance(body, dict) and body.get("language"):
        return C.normalize_language(body.get("language"))
    if user is not None:
        from scoring.services import get_user_language

        return get_user_language(user)
    if request is not None:
        header = request.headers.get("Accept-Language") if hasattr(request, "headers") else None
        if header:
            return C.normalize_language(header)
    return "pt-BR"


def preview(answers_raw, chosen_profile_raw=None, *, language: str = "pt-BR", version: str = C.PROFILES_VERSION) -> dict:
    canonical_answers, chosen_profile = validate_quiz_payload(answers_raw, chosen_profile_raw)
    return engine.calculate(canonical_answers, chosen_profile, language=language, version=version)


def restriction_lists(answers: dict) -> tuple[list[str], list[str], list[str], bool]:
    restrictions = (answers or {}).get("restrictions")
    if not isinstance(restrictions, dict) or not restrictions:
        return [], [], [], False
    return (
        list(restrictions.get("allergies") or []),
        list(restrictions.get("intolerances") or []),
        list(restrictions.get("preferences") or []),
        bool(restrictions.get("none")),
    )


def derive_legacy_profile_fields(answers: dict) -> dict:
    """Mirror quiz answers into the legacy profile columns (for compatibility/read).

    Scoring for quiz users reads the new fields directly (see scoring.services),
    so these mirrors must not be double-counted by the engine.
    """
    goals = list((answers or {}).get("goals") or [])
    goal = ""
    for candidate in goals:
        if candidate in LEGACY_GOAL_MAP:
            goal = LEGACY_GOAL_MAP[candidate]
            break
    allergies, intolerances, preferences, restrictions_none = restriction_lists(answers)
    legacy_restrictions: list[str] = []
    for item in intolerances + preferences:
        mapped = LEGACY_RESTRICTION_MAP.get(item)
        if mapped and mapped not in legacy_restrictions:
            legacy_restrictions.append(mapped)
    return {
        "goal": goal,
        "goals": goals,
        "priorities": list((answers or {}).get("priorities") or []),
        "behavior": (answers or {}).get("behavior") or "",
        "context": (answers or {}).get("context") or "",
        "restrictions": legacy_restrictions,
        "allergies": list(allergies),
        "intolerances": list(intolerances),
        "preferences": list(preferences),
        "restrictions_none": restrictions_none,
        "answers": answers,
        "quiz_version": C.PROFILES_VERSION,
    }


def _percent_for(result: dict | None, profile_id: str | None):
    if not result or not profile_id:
        return None
    for item in result.get("composition") or []:
        if item.get("profile") == profile_id:
            return item.get("percent")
    return None


def _apply_legacy_fields(profile, canonical_answers: dict) -> None:
    fields = derive_legacy_profile_fields(canonical_answers)
    for key, value in fields.items():
        setattr(profile, key, value)
    profile.save()


@transaction.atomic
def persist_identity(
    user,
    canonical_answers: dict,
    chosen_profile: str | None,
    *,
    emit_events: bool = True,
    is_signup: bool = False,
) -> dict:
    """Persist answers + chosen profile, recalculate and emit domain events.

    `canonical_answers` must already be validated. Returns a dict with the
    identity, the base snapshot result and flags (primary_changed/switched).
    """
    from accounts.services import get_or_create_profile

    identity = ProfileIdentity.objects.select_for_update().filter(user=user).first()
    had_existing = identity is not None
    old_result = dict(identity.result or {}) if identity else {}
    old_chosen = (identity.chosen_profile or "") if identity else ""
    old_primary = old_result.get("primary") or ""
    old_calculated = old_result.get("calculated_primary") or ""

    base_result = engine.calculate(canonical_answers, chosen_profile, language="pt-BR")
    new_chosen = chosen_profile or ""
    if base_result.get("status") == "incomplete" or new_chosen == base_result.get("calculated_primary"):
        # Choosing the calculated profile or answering an incomplete quiz is not an override/signal.
        new_chosen = ""
    now = timezone.now()

    if identity is None:
        identity = ProfileIdentity.objects.create(
            user=user,
            version=C.PROFILES_VERSION,
            answers=canonical_answers,
            chosen_profile=new_chosen,
            result=base_result,
            computed_at=now,
        )
    else:
        identity.version = C.PROFILES_VERSION
        identity.answers = canonical_answers
        identity.chosen_profile = new_chosen
        identity.result = base_result
        identity.computed_at = now
        identity.save()

    profile = get_or_create_profile(user)
    _apply_legacy_fields(profile, canonical_answers)

    flags = {"primary_changed": False, "profile_switched": False}
    if had_existing and not is_signup:
        new_primary = base_result.get("primary")
        # A switch is a change of the chosen override (or clearing it back to calculated).
        if old_chosen != new_chosen:
            flags["profile_switched"] = True
            from_profile = old_primary or base_result.get("calculated_primary")
            from_percent = _percent_for(old_result, from_profile)
            if from_percent is None:
                from_percent = _percent_for(base_result, from_profile)
            if emit_events:
                emit_event(
                    "profile.switched",
                    {
                        "user_id": str(user.id),
                        "from_profile": from_profile,
                        "to": new_primary,
                        "percent_from": from_percent,
                        "percent_to": _percent_for(base_result, new_primary),
                        "calculated_primary": base_result.get("calculated_primary"),
                        "version": C.PROFILES_VERSION,
                    },
                    aggregate_type="user",
                    aggregate_id=str(user.id),
                )
        # Primary changed by recalculation without an override → app announces "Seu perfil agora é O X".
        if old_result and not new_chosen and old_calculated and old_calculated != base_result.get("calculated_primary"):
            flags["primary_changed"] = True
            if emit_events:
                emit_event(
                    "profile.primary_changed",
                    {
                        "user_id": str(user.id),
                        "from": old_calculated,
                        "to": base_result.get("calculated_primary"),
                        "calculated_primary": base_result.get("calculated_primary"),
                        "had_chosen_profile": bool(old_chosen),
                        "version": C.PROFILES_VERSION,
                    },
                    aggregate_type="user",
                    aggregate_id=str(user.id),
                )

    return {
        "identity": identity,
        "result": base_result,
        "primary_changed": flags["primary_changed"],
        "profile_switched": flags["profile_switched"],
    }


def identity_payload(identity: ProfileIdentity | None, language: str = "pt-BR") -> dict | None:
    """Return the current localized result for a persisted identity."""
    if identity is None:
        return None
    answers = identity.answers if isinstance(identity.answers, dict) else {}
    chosen = identity.chosen_profile or None
    return engine.calculate(answers, chosen, language=language, version=C.PROFILES_VERSION)


def get_identity_payload(user, language: str = "pt-BR") -> dict | None:
    identity = ProfileIdentity.objects.filter(user=user).first()
    return identity_payload(identity, language=language) if identity else None


def recalculate_identity(
    identity: ProfileIdentity, *, emit_events: bool = True, version: str | None = None
) -> dict:
    """Recalculate one persisted identity with the current version/catalog."""
    from accounts.models import UserProfile

    version = version or C.PROFILES_VERSION
    old_result = dict(identity.result or {})
    old_version = identity.version
    answers = identity.answers if isinstance(identity.answers, dict) else {}
    chosen = identity.chosen_profile or None
    new_result = engine.calculate(answers, chosen, language="pt-BR", version=version)
    new_chosen = chosen or ""
    if new_result.get("status") == "incomplete" or new_chosen == new_result.get("calculated_primary"):
        new_chosen = ""
    with transaction.atomic():
        identity.version = version
        if identity.chosen_profile != new_chosen:
            identity.chosen_profile = new_chosen
        identity.result = new_result
        identity.computed_at = timezone.now()
        identity.save(update_fields=["version", "chosen_profile", "result", "computed_at", "updated_at"])
        fields = derive_legacy_profile_fields(answers)
        fields["quiz_version"] = version
        UserProfile.objects.filter(user_id=identity.user_id).update(**fields, updated_at=timezone.now())
        if (
            emit_events
            and old_result
            and not new_chosen
            and old_result.get("calculated_primary")
            and old_result.get("calculated_primary") != new_result.get("calculated_primary")
        ):
            emit_event(
                "profile.primary_changed",
                {
                    "user_id": str(identity.user_id),
                    "from": old_result.get("calculated_primary"),
                    "to": new_result.get("calculated_primary"),
                    "calculated_primary": new_result.get("calculated_primary"),
                    "had_chosen_profile": bool(chosen),
                    "version": version,
                },
                aggregate_type="user",
                aggregate_id=str(identity.user_id),
            )
        if emit_events:
            emit_event(
                "profile.recalculated",
                {
                    "user_id": str(identity.user_id),
                    "version": version,
                    "from_version": old_version,
                    "primary": new_result.get("primary"),
                    "secondary": new_result.get("secondary"),
                    "status": new_result.get("status"),
                },
                aggregate_type="user",
                aggregate_id=str(identity.user_id),
            )
    return new_result
