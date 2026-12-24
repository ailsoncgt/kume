from __future__ import annotations

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasEntitlement, IsRegisteredUser
from insights import services


class InsightsView(APIView):
    permission_classes = [IsRegisteredUser, HasEntitlement]
    required_entitlement = "insights"

    def get(self, request, *args, **kwargs):
        period = str(request.query_params.get("period") or "week").strip().lower()
        return Response(services.compute_insights(request.user, period), status=status.HTTP_200_OK)
