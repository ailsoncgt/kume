from __future__ import annotations

import base64
import binascii
import re
import uuid
from datetime import datetime

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.text import slugify

from catalog.codes import canonical_additive_code, normalize_barcode
from core.exceptions import validation_error
from core.models import Country
from core.services import emit_event
from core.tasks import enqueue
from integrations.storage import delete_object, save_bytes

ALLOWED_PHOTO_TYPES = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}


def generate_handle(name: str) -> str:
    from accounts.models import User

    base = slugify(name or "")[:40] or "usuario"
    for _ in range(20):
        candidate = f"{base}-{uuid.uuid4().hex[:4]}"
        if not User.objects.filter(handle=candidate).exists():
            return candidate
    return f"usuario-{uuid.uuid4().hex[:8]}"


def build_billing_ids(user) -> dict:
    token = str(uuid.uuid5(uuid.NAMESPACE_URL, f"kume:user:{user.id}:billing"))
    return {"app_account_token": token, "obfuscated_account_id": token}


def get_or_create_profile(user):
    from accounts.models import UserProfile

    profile, _ = UserProfile.objects.get_or_create(user=user)
    return profile


def get_or_create_settings(user):
    from accounts.models import UserSettings

    settings_obj, _ = UserSettings.objects.get_or_create(user=user)
    return settings_obj


def normalize_string_list(value, field_name: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise validation_error(f"`{field_name}` deve ser uma lista de textos.", {field_name: ["Lista inválida."]})
    cleaned = []
    for item in value:
        text = item.strip()
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned


def normalize_profile_payload(data: dict) -> dict:
    if not isinstance(data, dict):
        raise validation_error("Perfil inválido.", {"profile": ["Objeto esperado."]})
    goal = data.get("goal") or ""
    if not isinstance(goal, str):
        raise validation_error("Objetivo inválido.", {"goal": ["Texto esperado."]})
    restrictions = [item.lower() for item in normalize_string_list(data.get("restrictions"), "restrictions")]
    allergies = [item.lower() for item in normalize_string_list(data.get("allergies"), "allergies")]
    raw_additives = normalize_string_list(data.get("avoid_additives"), "avoid_additives")
    avoid_additives = []
    for item in raw_additives:
        code = canonical_additive_code(item)
        if code and code not in avoid_additives:
            avoid_additives.append(code)
    return {
        "goal": goal.strip().lower(),
        "restrictions": restrictions,
        "allergies": allergies,
        "avoid_additives": avoid_additives,
    }


def _resolve_country(code) -> Country | None:
    if code in (None, ""):
        return None
    if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z]{2}", code.strip()):
        raise validation_error("País inválido.", {"country": ["Use o código ISO de 2 letras (ex.: BR)."]})
    normalized = code.strip().upper()
    country, _ = Country.objects.get_or_create(code=normalized, defaults={"name": normalized, "timezone": "UTC"})
    return country


def _parse_scanned_at(value):
    if value in (None, ""):
        return timezone.now()
    if isinstance(value, datetime):
        dt = value
    else:
        from django.utils.dateparse import parse_datetime

        dt = parse_datetime(str(value))
        if dt is None:
            raise validation_error("`scanned_at` inválido.", {"local_scans": ["Data ISO 8601 esperada."]})
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.utc)
    return dt


def _create_local_scans(user, local_scans) -> None:
    if local_scans in (None, []):
        return
    if not isinstance(local_scans, list):
        raise validation_error("`local_scans` deve ser uma lista.", {"local_scans": ["Lista esperada."]})
    from library.services import record_scan

    for item in local_scans:
        if not isinstance(item, dict):
            raise validation_error("Item de `local_scans` inválido.", {"local_scans": ["Objeto esperado."]})
        try:
            barcode = normalize_barcode(item.get("barcode"))
        except ValueError as exc:
            raise validation_error("Barcode inválido em `local_scans`.", {"local_scans": [str(exc)]}) from exc
        scanned_at = _parse_scanned_at(item.get("scanned_at"))
        record_scan(user, barcode, source="onboarding", scanned_at=scanned_at)


def get_or_create_user_from_token(uid: str, claims: dict, data: dict) -> tuple[object, bool]:
    from accounts.models import User

    existing = User.objects.filter(firebase_uid=uid).first()
    if existing:
        return existing, False

    if not isinstance(data, dict):
        raise validation_error()
    quiz_input = _extract_quiz_input(data)
    if quiz_input is not None:
        from profiles.validators import validate_answers, validate_chosen_profile

        raw_answers, raw_chosen = quiz_input
        canonical_answers = validate_answers(raw_answers)
        chosen_profile = validate_chosen_profile(raw_chosen)
        profile_data = None
    else:
        canonical_answers = None
        chosen_profile = None
        profile_data = normalize_profile_payload(data.get("profile") or {})
    if data.get("name") not in (None, "") and not isinstance(data.get("name"), str):
        raise validation_error("`name` inválido.", {"name": ["Texto esperado."]})
    name = (data.get("name") or claims.get("name") or "").strip()
    if len(name) > 250:
        raise validation_error("`name` muito longo.", {"name": ["Máximo de 250 caracteres."]})
    email = data.get("email") or claims.get("email") or None
    if email is not None:
        email = str(email).strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise validation_error("`email` inválido.", {"email": ["E-mail inválido."]})
    country = _resolve_country(data.get("country"))
    firebase_claim = claims.get("firebase") if isinstance(claims.get("firebase"), dict) else {}
    provider = str(firebase_claim.get("sign_in_provider") or claims.get("sign_in_provider") or "")[:50]

    try:
        with transaction.atomic():
            user = User(
                firebase_uid=uid,
                email=email,
                name=name,
                country=country,
                handle=generate_handle(name),
                language=str(data.get("language") or "pt-BR")[:10],
                sign_in_provider=provider,
            )
            user.set_unusable_password()
            user.save()
            if profile_data is not None:
                profile = get_or_create_profile(user)
                profile.goal = profile_data["goal"]
                profile.restrictions = profile_data["restrictions"]
                profile.allergies = profile_data["allergies"]
                profile.avoid_additives = profile_data["avoid_additives"]
                profile.save()
            else:
                from profiles.services import persist_identity

                persist_identity(
                    user,
                    canonical_answers,
                    chosen_profile,
                    emit_events=False,
                    is_signup=True,
                )
                legacy_profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
                raw_avoid = (
                    data.get("avoid_additives")
                    if "avoid_additives" in data
                    else legacy_profile.get("avoid_additives")
                )
                if raw_avoid:
                    explicit = normalize_profile_payload({"avoid_additives": raw_avoid})["avoid_additives"]
                    if explicit:
                        profile = get_or_create_profile(user)
                        profile.avoid_additives = explicit
                        profile.save(update_fields=["avoid_additives", "updated_at"])
            get_or_create_settings(user)
            _create_local_scans(user, data.get("local_scans"))
            transaction.on_commit(lambda: emit_event("user.created", {"user_id": str(user.id)}, aggregate_type="user", aggregate_id=str(user.id)))
    except IntegrityError:
        existing = User.objects.filter(firebase_uid=uid).first()
        if existing:
            return existing, False
        raise
    return user, True


def _resolve_language(user, language=None) -> str:
    from profiles import catalog
    from scoring.services import get_user_language

    if language:
        return catalog.normalize_language(language)
    return get_user_language(user)


def _serialize_profile(user, profile, language: str = "pt-BR", include_identity: bool = True) -> dict:
    from profiles.models import ProfileIdentity
    from profiles.services import identity_payload

    identity = ProfileIdentity.objects.filter(user=user).first()
    payload = {
        "goal": profile.goal,
        "restrictions": profile.restrictions,
        "allergies": profile.allergies,
        "avoid_additives": profile.avoid_additives,
        "goals": profile.goals,
        "priorities": profile.priorities,
        "behavior": profile.behavior,
        "context": profile.context,
        "intolerances": profile.intolerances,
        "preferences": profile.preferences,
        "restrictions_none": profile.restrictions_none,
        "answers": profile.answers,
        "chosen_profile": (identity.chosen_profile or None) if identity else None,
        "quiz_version": profile.quiz_version,
        "version": profile.version,
        "updated_at": profile.updated_at,
    }
    if include_identity:
        payload["identity"] = identity_payload(identity, language=language) if identity else None
    return payload


def serialize_profile(user, language: str | None = None) -> dict:
    profile = get_or_create_profile(user)
    return _serialize_profile(user, profile, language=_resolve_language(user, language))


def _extract_quiz_input(data: dict):
    """Return (raw_answers, raw_chosen_profile) when the payload carries quiz data."""
    profile_input = data.get("profile") if isinstance(data.get("profile"), dict) else {}
    has_answers = "answers" in data or "answers" in profile_input
    has_chosen = "chosen_profile" in data or "chosen_profile" in profile_input
    if not has_answers and not has_chosen:
        return None
    if "answers" in data:
        raw_answers = data.get("answers")
    else:
        raw_answers = profile_input.get("answers")
    if "chosen_profile" in data:
        raw_chosen = data.get("chosen_profile")
    else:
        raw_chosen = profile_input.get("chosen_profile")
    return raw_answers, raw_chosen


def update_profile(user, data: dict) -> dict:
    if not isinstance(data, dict):
        raise validation_error("Perfil inválido.", {"profile": ["Objeto esperado."]})
    from profiles.validators import validate_answers, validate_chosen_profile

    has_answers = "answers" in data
    has_chosen = "chosen_profile" in data
    language = _resolve_language(user, data.get("language"))

    flags = {"primary_changed": False, "profile_switched": False}
    explicit_avoid_additives = None
    if has_answers or has_chosen:
        from profiles.models import ProfileIdentity
        from profiles.services import persist_identity

        if "avoid_additives" in data:
            explicit_avoid_additives = normalize_profile_payload(
                {"avoid_additives": data.get("avoid_additives")}
            )["avoid_additives"]
        if has_answers:
            canonical_answers = validate_answers(data.get("answers"))
            if has_chosen:
                chosen_profile = validate_chosen_profile(data.get("chosen_profile"))
            else:
                existing = ProfileIdentity.objects.filter(user=user).first()
                chosen_profile = (existing.chosen_profile or None) if existing else None
        else:
            existing = ProfileIdentity.objects.filter(user=user).first()
            if existing is None:
                raise validation_error(
                    "Responda o quiz antes de escolher outro perfil.",
                    {"chosen_profile": ["Responda o quiz antes de escolher outro perfil."]},
                )
            canonical_answers = validate_answers(existing.answers)
            chosen_profile = validate_chosen_profile(data.get("chosen_profile"))

        with transaction.atomic():
            result = persist_identity(user, canonical_answers, chosen_profile, emit_events=True)
            flags = {
                "primary_changed": bool(result.get("primary_changed")),
                "profile_switched": bool(result.get("profile_switched")),
            }
            profile = get_or_create_profile(user)
            if explicit_avoid_additives is not None:
                profile.avoid_additives = explicit_avoid_additives
            profile.version += 1
            profile.save()
            from scoring.tasks import warm_user_scores

            enqueue(warm_user_scores, str(user.id))
            emit_event(
                "user.profile_updated",
                {"user_id": str(user.id), "profile_version": profile.version},
                aggregate_type="user",
                aggregate_id=str(user.id),
            )
        payload = _serialize_profile(user, profile, language=language)
        payload.update(flags)
        return payload

    normalized = normalize_profile_payload(data)
    with transaction.atomic():
        profile = get_or_create_profile(user)
        profile.goal = normalized["goal"]
        profile.restrictions = normalized["restrictions"]
        profile.allergies = normalized["allergies"]
        profile.avoid_additives = normalized["avoid_additives"]
        profile.version += 1
        profile.save()
        from scoring.tasks import warm_user_scores

        enqueue(warm_user_scores, str(user.id))
        emit_event(
            "user.profile_updated",
            {"user_id": str(user.id), "profile_version": profile.version},
            aggregate_type="user",
            aggregate_id=str(user.id),
        )
    payload = _serialize_profile(user, profile, language=language)
    payload.update(flags)
    return payload


def build_user_payload(user, request=None, language: str | None = None) -> dict:
    from accounts.models import UserSettings
    from gamification.services import get_level_payload, reviewer_eligible
    from integrations.storage import media_url
    from subscriptions.services import get_entitlements_payload

    resolved_language = _resolve_language(user, language)
    profile = get_or_create_profile(user)
    profile_payload = _serialize_profile(user, profile, language=resolved_language)
    identity = profile_payload.pop("identity")
    settings_obj, _ = UserSettings.objects.get_or_create(user=user)
    if identity is not None:
        profile_complete = identity.get("status") == "complete"
    else:
        profile_complete = bool(profile_payload["goal"])
    return {
        "id": str(user.id),
        "name": user.name,
        "email": user.email,
        "country": user.country.code if user.country else None,
        "handle": user.handle,
        "language": user.language,
        "profile_photo_url": media_url(user.profile_photo, request, public=True),
        "profile": profile_payload,
        "identity": identity,
        "settings": {
            "language": settings_obj.language,
            "push_enabled": settings_obj.push_enabled,
            "hide_name_in_league": settings_obj.hide_name_in_league,
            "privacy": settings_obj.privacy,
        },
        "plan": get_entitlements_payload(user),
        "level": get_level_payload(user),
        "flags": {
            "profile_complete": profile_complete,
            "reviewer": reviewer_eligible(user),
            "staff": bool(user.is_staff),
        },
        "billing_ids": build_billing_ids(user),
    }


def decode_photo_payload(data: dict | None, files) -> tuple[bytes, str]:
    if files and "photo" in files:
        uploaded = files["photo"]
        content_type = (getattr(uploaded, "content_type", "") or "").lower()
        return uploaded.read(), content_type
    raw = (data or {}).get("photo")
    if not isinstance(raw, str) or not raw.strip():
        raise validation_error("Foto obrigatória.", {"photo": ["Envie `photo`."]})
    raw = raw.strip()
    content_type = "image/jpeg"
    if raw.startswith("data:"):
        match = re.match(r"data:([^;,]+);base64,(.*)$", raw, flags=re.DOTALL)
        if not match:
            raise validation_error("Foto em base64 inválida.", {"photo": ["Data URI inválida."]})
        content_type = match.group(1).lower()
        raw = match.group(2)
    try:
        content = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise validation_error("Foto em base64 inválida.", {"photo": ["Base64 inválido."]}) from exc
    return content, content_type


def save_profile_photo(user, content: bytes, content_type: str) -> str:
    content_type = (content_type or "").lower()
    if content_type not in ALLOWED_PHOTO_TYPES:
        raise validation_error("Tipo de imagem não suportado.", {"photo": ["Use JPEG, PNG ou WebP."]})
    max_bytes = settings.DEFAULT_PROFILE_PHOTO_MAX_SIZE_MB * 1024 * 1024
    if not content or len(content) > max_bytes:
        raise validation_error("Tamanho de imagem inválido.", {"photo": [f"Máximo de {settings.DEFAULT_PROFILE_PHOTO_MAX_SIZE_MB} MB."]})
    extension = ALLOWED_PHOTO_TYPES[content_type]
    key = f"profile_photos/{uuid.uuid4()}.{extension}"
    old_key = user.profile_photo
    save_bytes(key, content, public=True, content_type=content_type)
    user.profile_photo = key
    user.save(update_fields=["profile_photo", "updated_at"])
    if old_key and old_key != key:
        delete_object(old_key, public=True)
    return key
