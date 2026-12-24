from __future__ import annotations

from accounts.services import normalize_profile_payload
from core.exceptions import DomainError, validation_error
from family.models import FamilyMember

DEFAULT_FAMILY_SEATS = 5


def family_seats_for(user) -> int:
    from subscriptions.services import _active_queryset, has_entitlement

    active = list(_active_queryset(user).select_related("plan"))
    seat_options = [
        sub.plan.family_seats
        for sub in active
        if sub.plan and "family" in (sub.plan.entitlements or []) and sub.plan.family_seats > 0
    ]
    if seat_options:
        return max(seat_options)
    return DEFAULT_FAMILY_SEATS if has_entitlement(user, "family") else 0


def serialize_member(member: FamilyMember) -> dict:
    return {
        "id": str(member.id),
        "name": member.name,
        "goal": member.goal,
        "restrictions": member.restrictions,
        "allergies": member.allergies,
        "avoid_additives": member.avoid_additives,
        "created_at": member.created_at,
    }


def member_profile(member: FamilyMember) -> dict:
    return {
        "goal": member.goal,
        "restrictions": list(member.restrictions or []),
        "allergies": list(member.allergies or []),
        "avoid_additives": list(member.avoid_additives or []),
    }


def add_member(owner, data: dict) -> FamilyMember:
    if not isinstance(data, dict):
        raise validation_error()
    name = str(data.get("name") or "").strip()[:120]
    if not name:
        raise validation_error("`name` obrigatório.", {"name": ["Este campo é obrigatório."]})
    seats = family_seats_for(owner)
    if FamilyMember.objects.filter(owner=owner).count() >= seats:
        raise DomainError("Limite de perfis da família atingido.", code="FAMILY_LIMIT_REACHED", status_code=400)
    profile = normalize_profile_payload(data)
    return FamilyMember.objects.create(
        owner=owner,
        name=name,
        goal=profile["goal"],
        restrictions=profile["restrictions"],
        allergies=profile["allergies"],
        avoid_additives=profile["avoid_additives"],
    )


def update_member(member: FamilyMember, data: dict) -> FamilyMember:
    if not isinstance(data, dict):
        raise validation_error()
    if "name" in data:
        name = str(data.get("name") or "").strip()[:120]
        if not name:
            raise validation_error("`name` obrigatório.", {"name": ["Este campo é obrigatório."]})
        member.name = name
    profile_input = {
        "goal": data.get("goal", member.goal),
        "restrictions": data.get("restrictions", member.restrictions),
        "allergies": data.get("allergies", member.allergies),
        "avoid_additives": data.get("avoid_additives", member.avoid_additives),
    }
    normalized = normalize_profile_payload(profile_input)
    member.goal = normalized["goal"]
    member.restrictions = normalized["restrictions"]
    member.allergies = normalized["allergies"]
    member.avoid_additives = normalized["avoid_additives"]
    member.save()
    return member
