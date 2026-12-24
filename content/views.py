from __future__ import annotations

from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from content.models import AppConfig, Category, MethodologyVersion
from profiles import catalog as profile_catalog
from profiles.services import preview as profile_preview
from profiles.services import resolve_language
from scoring.methodology import DEFAULT_METHODOLOGY


class PublicAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]


class ConfigView(PublicAPIView):
    def get(self, request, *args, **kwargs):
        config = AppConfig.objects.filter(key="default").first()
        if config is None:
            data = {
                "min_app_version": {"ios": "", "android": ""},
                "flags": {},
                "texts": {},
                "updated_at": None,
            }
        else:
            data = {
                "min_app_version": {
                    "ios": config.min_app_version_ios,
                    "android": config.min_app_version_android,
                },
                "flags": config.flags,
                "texts": config.texts,
                "updated_at": config.updated_at,
            }
        return Response(data, status=status.HTTP_200_OK)


class OnboardingQuestionsView(PublicAPIView):
    def get(self, request, *args, **kwargs):
        language = resolve_language(request, {"language": request.query_params.get("language") or ""})
        return Response(
            {
                "version": profile_catalog.PROFILES_VERSION,
                "questions": profile_catalog.questions_payload(language),
            },
            status=status.HTTP_200_OK,
        )


class ProfilePreviewView(PublicAPIView):
    """Stateless Perfis v1 preview (POST /core/onboarding/profile-preview/)."""

    def post(self, request, *args, **kwargs):
        from profiles.validators import invalid_answers

        body = request.data if isinstance(request.data, dict) else {}
        if "answers" not in body:
            raise invalid_answers({"answers": ["Este campo é obrigatório."]})
        raw_answers = body.get("answers")
        if not isinstance(raw_answers, dict):
            raise invalid_answers({"answers": ["Objeto esperado."]})
        chosen_profile = body.get("chosen_profile")
        language = resolve_language(request, body)
        result = profile_preview(raw_answers, chosen_profile, language=language)
        return Response(result, status=status.HTTP_200_OK)


class CategoriesView(PublicAPIView):
    def get(self, request, *args, **kwargs):
        language = resolve_language(request, {"language": request.query_params.get("language") or ""})
        categories = list(Category.objects.filter(is_active=True))
        children: dict = {}
        for category in categories:
            children.setdefault(category.parent_id, []).append(category)

        def build(parent_id):
            result = []
            for category in sorted(children.get(parent_id, []), key=lambda c: (c.order, c.name)):
                result.append(
                    {
                        "id": str(category.id),
                        "slug": category.slug,
                        "name": category.localized_name(language),
                        "icon": category.icon,
                        "children": build(category.id),
                    }
                )
            return result

        return Response({"categories": build(None)}, status=status.HTTP_200_OK)


class MethodologyView(PublicAPIView):
    def get(self, request, *args, **kwargs):
        language = resolve_language(request, {"language": request.query_params.get("language") or ""})
        active = MethodologyVersion.objects.filter(is_active=True).first()
        profiles_section = profile_catalog.methodology_payload(language)
        if active is not None:
            return Response(
                {
                    "version": active.version,
                    "weights": active.weights,
                    "sources": active.sources,
                    "changelog": active.changelog,
                    "updated_at": active.updated_at,
                    "profiles": profiles_section,
                },
                status=status.HTTP_200_OK,
            )
        return Response(
            {
                "version": DEFAULT_METHODOLOGY["version"],
                "weights": DEFAULT_METHODOLOGY["weights"],
                "sources": DEFAULT_METHODOLOGY["sources"],
                "changelog": "Metodologia inicial v1.",
                "updated_at": None,
                "profiles": profiles_section,
            },
            status=status.HTTP_200_OK,
        )
