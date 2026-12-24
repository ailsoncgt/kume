from __future__ import annotations

import uuid

from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsRegisteredUser
from core.exceptions import validation_error
from core.pagination import StandardPagination
from notifications import services
from notifications.models import Notification


class DeviceView(APIView):
    permission_classes = [IsRegisteredUser]

    def post(self, request, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        services.register_device(
            request.user,
            registration_id=body.get("registration_id"),
            type=body.get("type"),
            device_id=body.get("device_id"),
        )
        return Response(status=status.HTTP_201_CREATED)


class DisableDeviceView(APIView):
    permission_classes = [IsRegisteredUser]

    def post(self, request, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        services.disable_device(request.user, body.get("device_id"))
        return Response({"message": "device_disabled"}, status=status.HTTP_200_OK)


class NotificationListView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        queryset = Notification.objects.filter(user=request.user)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        items = [services.serialize_notification(notification) for notification in page]
        return paginator.get_paginated_response(items)


class NotificationReadView(APIView):
    permission_classes = [IsRegisteredUser]

    def post(self, request, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        queryset = Notification.objects.filter(user=request.user, read_at__isnull=True)
        ids = body.get("ids")
        if ids is not None:
            if not isinstance(ids, list):
                raise validation_error("`ids` deve ser uma lista.", {"ids": ["Lista de UUIDs esperada."]})
            parsed = []
            for raw in ids:
                try:
                    parsed.append(uuid.UUID(str(raw)))
                except ValueError as exc:
                    raise validation_error("ID inválido em `ids`.", {"ids": [f"UUID inválido: {raw}"]}) from exc
            queryset = queryset.filter(id__in=parsed)
        updated = queryset.update(read_at=timezone.now(), updated_at=timezone.now())
        return Response({"updated": updated}, status=status.HTTP_200_OK)
