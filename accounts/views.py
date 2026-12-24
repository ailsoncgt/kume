from __future__ import annotations

from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsFirebaseTokenOnly, IsRegisteredUser
from accounts.services import (
    build_user_payload,
    decode_photo_payload,
    get_or_create_settings,
    get_or_create_user_from_token,
    save_profile_photo,
    serialize_profile,
    update_profile,
)
from core.exceptions import DomainError, user_not_found, validation_error
from integrations.firebase.auth import FirebaseUnavailable, delete_user
from integrations.storage import delete_object, media_url


def _account_disabled():
    return DomainError("Conta desativada.", code="ACCOUNT_DISABLED", status_code=status.HTTP_403_FORBIDDEN)


class LoginView(APIView):
    permission_classes = [IsFirebaseTokenOnly]

    def get(self, request, *args, **kwargs):
        user = User.objects.select_related("country").filter(firebase_uid=request.firebase_uid).first()
        if user is None:
            raise user_not_found()
        if not user.is_active:
            raise _account_disabled()
        return Response(build_user_payload(user, request), status=status.HTTP_200_OK)


class UserView(APIView):
    def get_permissions(self):
        if self.request.method == "POST":
            return [IsFirebaseTokenOnly()]
        return [IsRegisteredUser()]

    def post(self, request, *args, **kwargs):
        existing = User.objects.filter(firebase_uid=request.firebase_uid).first()
        if existing is not None:
            if not existing.is_active:
                raise _account_disabled()
            return Response(build_user_payload(existing, request), status=status.HTTP_200_OK)
        user, created = get_or_create_user_from_token(request.firebase_uid, request.firebase_claims, request.data)
        if not user.is_active:
            raise _account_disabled()
        return Response(
            build_user_payload(user, request),
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    def patch(self, request, *args, **kwargs):
        user = request.user
        data = request.data if isinstance(request.data, dict) else {}
        if "name" in data:
            if not isinstance(data["name"], str):
                raise validation_error("`name` inválido.", {"name": ["Texto esperado."]})
            user.name = data["name"].strip()[:250]
            user.save(update_fields=["name", "updated_at"])
        return Response(build_user_payload(user, request), status=status.HTTP_200_OK)


class ProfilePhotoView(APIView):
    permission_classes = [IsRegisteredUser]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def post(self, request, *args, **kwargs):
        content, content_type = decode_photo_payload(request.data if isinstance(request.data, dict) else {}, request.FILES)
        key = save_profile_photo(request.user, content, content_type)
        return Response({"profile_photo_url": media_url(key, request, public=True)}, status=status.HTTP_200_OK)


class UserProfileView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        return Response(serialize_profile(request.user), status=status.HTTP_200_OK)

    def put(self, request, *args, **kwargs):
        payload = update_profile(request.user, request.data)
        return Response(payload, status=status.HTTP_200_OK)


class UserSettingsView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        obj = get_or_create_settings(request.user)
        return Response(
            {
                "language": obj.language,
                "push_enabled": obj.push_enabled,
                "hide_name_in_league": obj.hide_name_in_league,
                "privacy": obj.privacy,
            }
        )

    def patch(self, request, *args, **kwargs):
        obj = get_or_create_settings(request.user)
        data = request.data if isinstance(request.data, dict) else {}
        errors = {}
        if "language" in data:
            if not isinstance(data["language"], str) or len(data["language"]) > 10:
                errors["language"] = ["Idioma inválido."]
            else:
                obj.language = data["language"]
                request.user.language = data["language"]
                request.user.save(update_fields=["language", "updated_at"])
        if "push_enabled" in data:
            if not isinstance(data["push_enabled"], bool):
                errors["push_enabled"] = ["Booleano esperado."]
            else:
                obj.push_enabled = data["push_enabled"]
        if "hide_name_in_league" in data:
            if not isinstance(data["hide_name_in_league"], bool):
                errors["hide_name_in_league"] = ["Booleano esperado."]
            else:
                obj.hide_name_in_league = data["hide_name_in_league"]
        if "privacy" in data:
            if not isinstance(data["privacy"], dict):
                errors["privacy"] = ["Objeto esperado."]
            else:
                obj.privacy = data["privacy"]
        if errors:
            raise validation_error("Dados inválidos.", errors)
        obj.save()
        return Response(
            {
                "language": obj.language,
                "push_enabled": obj.push_enabled,
                "hide_name_in_league": obj.hide_name_in_league,
                "privacy": obj.privacy,
            }
        )


class DeleteUserView(APIView):
    permission_classes = [IsRegisteredUser]

    def delete(self, request, *args, **kwargs):
        user = request.user
        profile_photo_key = user.profile_photo
        private_keys = []
        try:
            from contributions.models import SubmissionPhoto

            private_keys.extend(
                SubmissionPhoto.objects.filter(submission__user=user).values_list("object_key", flat=True)
            )
        except Exception:  # pragma: no cover - defensive
            pass
        try:
            delete_user(user.firebase_uid)
        except FirebaseUnavailable as exc:
            raise DomainError(
                "Não foi possível excluir a conta no Firebase; tente novamente.",
                code="SERVICE_UNAVAILABLE",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            ) from exc
        user.delete()
        if profile_photo_key:
            delete_object(profile_photo_key, public=True)
        for key in private_keys:
            delete_object(key)
        return Response(status=status.HTTP_204_NO_CONTENT)
