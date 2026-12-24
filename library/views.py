from __future__ import annotations

import uuid

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsRegisteredUser
from catalog.models import Product
from core.exceptions import not_found, product_not_found, validation_error
from core.pagination import StandardPagination
from library.models import Favorite, ScanHistoryItem, ShoppingListItem
from library.services import (
    serialize_favorite,
    serialize_history_item,
    serialize_shopping_item,
    sync_history,
)


def _parse_uuid(value, field="id"):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError) as exc:
        raise validation_error(f"`{field}` inválido.", {field: ["UUID esperado."]}) from exc


class HistoryView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        queryset = (
            ScanHistoryItem.objects.filter(user=request.user)
            .select_related("product")
            .prefetch_related("product__additives")
        )
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        items = [serialize_history_item(item, request.user, request) for item in page]
        return paginator.get_paginated_response(items)

    def post(self, request, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        items = body.get("items") if "items" in body else body.get("scans")
        if items is None and isinstance(body.get("history"), list):
            items = body.get("history")
        result = sync_history(request.user, items)
        return Response(result, status=status.HTTP_200_OK)

    def delete(self, request, *args, **kwargs):
        ScanHistoryItem.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class HistoryDetailView(APIView):
    permission_classes = [IsRegisteredUser]

    def delete(self, request, item_id, *args, **kwargs):
        item = ScanHistoryItem.objects.filter(user=request.user, pk=item_id).first()
        if item is None:
            raise not_found("NOT_FOUND", "Item de histórico não encontrado.")
        item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class FavoritesView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        queryset = (
            Favorite.objects.filter(user=request.user)
            .select_related("product")
            .prefetch_related("product__additives")
        )
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        items = [serialize_favorite(favorite, request.user, request) for favorite in page]
        return paginator.get_paginated_response(items)

    def post(self, request, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        if not body.get("product_id"):
            raise validation_error("`product_id` obrigatório.", {"product_id": ["Este campo é obrigatório."]})
        product_id = _parse_uuid(body.get("product_id"), "product_id")
        product = Product.objects.filter(pk=product_id, status=Product.STATUS_PUBLISHED).select_related("score").prefetch_related("additives").first()
        if product is None:
            raise product_not_found("none")
        favorite, created = Favorite.objects.get_or_create(user=request.user, product=product)
        favorite.product = product
        return Response(
            serialize_favorite(favorite, request.user, request),
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class FavoriteDetailView(APIView):
    permission_classes = [IsRegisteredUser]

    def delete(self, request, product_id, *args, **kwargs):
        Favorite.objects.filter(user=request.user, product_id=product_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ShoppingListView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        queryset = ShoppingListItem.objects.filter(user=request.user).select_related("product")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        items = [serialize_shopping_item(item, request) for item in page]
        return paginator.get_paginated_response(items)

    def post(self, request, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        product_id = body.get("product_id")
        custom_name = str(body.get("custom_name") or "").strip()[:200]
        quantity = str(body.get("quantity") or "").strip()[:50]
        if not product_id and not custom_name:
            raise validation_error(
                "Informe `product_id` ou `custom_name`.",
                {"product_id": ["Informe produto ou nome personalizado."]},
            )
        product = None
        if product_id:
            parsed = _parse_uuid(product_id, "product_id")
            product = Product.objects.filter(pk=parsed, status=Product.STATUS_PUBLISHED).first()
            if product is None:
                raise product_not_found("none")
        checked = bool(body.get("checked", False))
        item = ShoppingListItem.objects.create(
            user=request.user,
            product=product,
            custom_name=custom_name if product is None else custom_name,
            quantity=quantity,
            checked=checked,
        )
        return Response(serialize_shopping_item(item, request), status=status.HTTP_201_CREATED)


class ShoppingListDetailView(APIView):
    permission_classes = [IsRegisteredUser]

    def delete(self, request, item_id, *args, **kwargs):
        item = ShoppingListItem.objects.filter(user=request.user, pk=item_id).first()
        if item is None:
            raise not_found("NOT_FOUND", "Item da lista não encontrado.")
        item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
