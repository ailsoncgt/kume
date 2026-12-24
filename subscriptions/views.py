from __future__ import annotations

from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsRegisteredUser
from subscriptions import services


class PublicAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]


class PlansView(PublicAPIView):
    def get(self, request, *args, **kwargs):
        return Response({"plans": services.plans_payload()}, status=status.HTTP_200_OK)


class VerifyView(APIView):
    permission_classes = [IsRegisteredUser]

    def post(self, request, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        result = services.verify_purchase(request.user, body.get("provider"), body)
        return Response(result, status=status.HTTP_200_OK)


class RestoreView(APIView):
    permission_classes = [IsRegisteredUser]

    def post(self, request, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        result = services.restore_purchases(request.user, body.get("provider"), body)
        return Response(result, status=status.HTTP_200_OK)


class EntitlementsView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        return Response(services.get_entitlements_payload(request.user), status=status.HTTP_200_OK)


class AppleWebhookView(PublicAPIView):
    def post(self, request, *args, **kwargs):
        result = services.process_apple_webhook(request.data if isinstance(request.data, dict) else {})
        return Response(result, status=status.HTTP_200_OK)


class GoogleWebhookView(PublicAPIView):
    def post(self, request, *args, **kwargs):
        result = services.process_google_webhook(
            request.data if isinstance(request.data, dict) else {},
            authorization=request.headers.get("Authorization", ""),
        )
        return Response(result, status=status.HTTP_204_NO_CONTENT if result.get("processed") else status.HTTP_200_OK)
