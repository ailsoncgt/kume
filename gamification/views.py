from __future__ import annotations

from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsRegisteredUser
from core.exceptions import not_found
from gamification import services
from integrations.storage import media_url


class PublicAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]


class GamificationMeView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        return Response(services.get_me_payload(request.user), status=status.HTTP_200_OK)


class BadgesView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        return Response({"badges": services.get_badges_payload(request.user)}, status=status.HTTP_200_OK)


class LeagueView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        return Response(services.get_league_payload(request.user), status=status.HTTP_200_OK)


class RulesView(PublicAPIView):
    def get(self, request, *args, **kwargs):
        return Response(services.get_rules_payload(), status=status.HTTP_200_OK)


class PublicProfileView(PublicAPIView):
    def get(self, request, handle, *args, **kwargs):
        user = User.objects.filter(handle__iexact=handle, is_active=True).first()
        if user is None:
            raise not_found("USER_NOT_FOUND", "Perfil não encontrado.")
        badges = services.get_badges_payload(user)
        return Response(
            {
                "id": str(user.id),
                "handle": user.handle,
                "name": user.name,
                "profile_photo_url": media_url(user.profile_photo, request, public=True),
                "level": services.get_level_payload(user),
                "badges": [
                    {
                        "code": badge["code"],
                        "name": badge["name"],
                        "icon": badge["icon"],
                        "unlocked_at": badge["unlocked_at"],
                    }
                    for badge in badges
                    if badge["unlocked"]
                ],
                "member_since": user.created_at,
            },
            status=status.HTTP_200_OK,
        )
