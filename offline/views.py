from __future__ import annotations

from django.http import HttpResponse
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasEntitlement, IsRegisteredUser
from core.exceptions import not_found, validation_error
from offline import services
from offline.models import OfflinePack, OfflinePackVersion


class OfflineEntitlementMixin:
    permission_classes = [IsRegisteredUser, HasEntitlement]
    required_entitlement = "offline"


class ManifestView(OfflineEntitlementMixin, APIView):
    def get(self, request, *args, **kwargs):
        packs = []
        for pack in OfflinePack.objects.filter(is_active=True):
            latest = OfflinePackVersion.objects.filter(pack=pack).order_by("-version").first()
            packs.append(
                {
                    "id": str(pack.id),
                    "slug": pack.slug,
                    "name": pack.name,
                    "description": pack.description,
                    "scope": pack.scope,
                    "latest_version": latest.version if latest else None,
                    "product_count": latest.product_count if latest else 0,
                    "size_bytes": latest.size_bytes if latest else 0,
                    "checksum_sha256": latest.checksum_sha256 if latest else "",
                    "updated_at": latest.created_at if latest else pack.updated_at,
                }
            )
        return Response({"packs": packs}, status=status.HTTP_200_OK)


class PackDownloadView(OfflineEntitlementMixin, APIView):
    def get(self, request, pack_id, *args, **kwargs):
        pack = OfflinePack.objects.filter(pk=pack_id, is_active=True).first()
        if pack is None:
            raise not_found("NOT_FOUND", "Pacote offline não encontrado.")
        since_raw = request.query_params.get("since")
        since = None
        if since_raw not in (None, ""):
            try:
                since = int(since_raw)
            except (TypeError, ValueError) as exc:
                raise validation_error("`since` inválido.", {"since": ["Informe um número inteiro de versão."]}) from exc
            if since < 0:
                raise validation_error("`since` inválido.", {"since": ["Deve ser >= 0."]})
        result = services.download_pack(pack, since)
        response = HttpResponse(result["content"], content_type="application/gzip")
        response["Content-Disposition"] = f'attachment; filename="{result["filename"]}"'
        response["X-Kume-Pack-Version"] = str(result["version"])
        response["X-Kume-Pack-Full"] = "true" if result["full"] else "false"
        response["ETag"] = f'"{result["checksum_sha256"]}"'
        return response
