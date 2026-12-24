from __future__ import annotations

import uuid

from django.http import HttpResponse, HttpResponseRedirect
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsRegisteredUser
from catalog.models import Product
from catalog.services import build_product_payload, build_share_url, get_product_by_barcode
from core.exceptions import product_not_found, validation_error
from scoring.services import get_quality_payload
from sharing.models import SHARE_CHANNELS, ShareEvent
from sharing.services import og_etag, render_og_image


class PublicAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]


def _published_product(product_id):
    product = (
        Product.objects.filter(pk=product_id, status=Product.STATUS_PUBLISHED)
        .select_related("score")
        .prefetch_related("additives")
        .first()
    )
    if product is None:
        raise product_not_found("none")
    return product


class ShareProductView(PublicAPIView):
    def get(self, request, product_id, *args, **kwargs):
        product = _published_product(product_id)
        payload = build_product_payload(product, include_personal=False, request=request)
        return Response(payload, status=status.HTTP_200_OK)


class ShareOgImageView(PublicAPIView):
    def get(self, request, product_id, *args, **kwargs):
        product = _published_product(product_id)
        quality = get_quality_payload(product)
        etag = og_etag(product, quality)
        if request.headers.get("If-None-Match") == etag:
            response = HttpResponse(status=304)
            response["ETag"] = etag
            return response
        content = render_og_image(product, quality)
        response = HttpResponse(content, content_type="image/png")
        response["ETag"] = etag
        response["Cache-Control"] = "public, max-age=300"
        return response


class ShareBarcodeView(PublicAPIView):
    def get(self, request, ean, *args, **kwargs):
        product = get_product_by_barcode(ean)
        if product is None:
            raise product_not_found("none")
        return HttpResponseRedirect(build_share_url(product))


class ShareEventView(APIView):
    permission_classes = [IsRegisteredUser]

    def post(self, request, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        channel = str(body.get("channel") or "").strip().lower()
        if channel not in SHARE_CHANNELS:
            raise validation_error("Canal inválido.", {"channel": [f"Use: {', '.join(SHARE_CHANNELS)}."]})
        product_id = body.get("product_id")
        try:
            parsed_id = uuid.UUID(str(product_id))
        except (ValueError, TypeError) as exc:
            raise validation_error("`product_id` inválido.", {"product_id": ["UUID esperado."]}) from exc
        product = Product.objects.filter(pk=parsed_id, status=Product.STATUS_PUBLISHED).first()
        if product is None:
            raise product_not_found("none")
        event = ShareEvent.objects.create(user=request.user, product=product, channel=channel)
        return Response({"id": str(event.id)}, status=status.HTTP_201_CREATED)
