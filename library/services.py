from __future__ import annotations

import uuid
from datetime import datetime

from django.db import IntegrityError
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from catalog.codes import InvalidBarcode, normalize_barcode
from catalog.models import Product
from catalog.services import build_product_payload
from core.exceptions import DomainError, not_found, validation_error
from library.models import Favorite, ScanHistoryItem
from scoring.services import get_user_profile_dict


def _parse_scanned_at(value):
    if value in (None, ""):
        return timezone.now()
    if isinstance(value, datetime):
        dt = value
    else:
        dt = parse_datetime(str(value))
        if dt is None:
            raise ValueError("`scanned_at` inválido.")
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.utc)
    return dt


def record_scan(user, barcode: str, *, source: str = "scan", scanned_at=None, client_scan_id=None, product=None):
    """Record a scan, idempotently (client_scan_id and user+barcode+scanned_at)."""
    try:
        barcode = normalize_barcode(barcode)
    except InvalidBarcode as exc:
        raise validation_error(str(exc), {"barcode": [str(exc)]}) from exc
    if isinstance(client_scan_id, str) and client_scan_id:
        try:
            client_scan_id = uuid.UUID(client_scan_id)
        except ValueError as exc:
            raise validation_error("`client_scan_id` inválido.", {"client_scan_id": ["UUID esperado."]}) from exc
    if client_scan_id is not None:
        existing = ScanHistoryItem.objects.filter(user=user, client_scan_id=client_scan_id).first()
        if existing is not None:
            return existing, False
    scanned_at = _parse_scanned_at(scanned_at)
    if product is None:
        product = Product.objects.filter(barcode=barcode, status=Product.STATUS_PUBLISHED).first()
    existing = ScanHistoryItem.objects.filter(user=user, barcode=barcode, scanned_at=scanned_at).first()
    if existing is not None:
        if existing.product_id is None and product is not None:
            existing.product = product
            existing.save(update_fields=["product", "updated_at"])
        return existing, False
    try:
        item = ScanHistoryItem.objects.create(
            user=user,
            barcode=barcode,
            product=product,
            source=str(source or "scan")[:30],
            scanned_at=scanned_at,
            client_scan_id=client_scan_id,
        )
        return item, True
    except IntegrityError:
        existing = ScanHistoryItem.objects.filter(user=user, barcode=barcode, scanned_at=scanned_at).first()
        if existing is not None:
            return existing, False
        raise


def sync_history(user, items) -> dict:
    if not isinstance(items, list):
        raise validation_error("`items` deve ser uma lista.", {"items": ["Lista de scans esperada."]})
    accepted = 0
    duplicates = 0
    errors = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append({"index": index, "error": "Item inválido."})
            continue
        try:
            barcode = item.get("barcode")
            if not barcode:
                raise ValueError("barcode obrigatório.")
            source = item.get("source") or "offline"
            if not isinstance(source, str):
                raise ValueError("source inválido.")
            scanned_at = _parse_scanned_at(item.get("scanned_at"))
            client_scan_id = item.get("client_scan_id")
            if client_scan_id in ("", None):
                client_scan_id = None
            else:
                client_scan_id = str(uuid.UUID(str(client_scan_id)))
            _, created = record_scan(
                user,
                barcode,
                source=source,
                scanned_at=scanned_at,
                client_scan_id=client_scan_id,
            )
            if created:
                accepted += 1
            else:
                duplicates += 1
        except (ValueError, DomainError) as exc:
            errors.append({"index": index, "error": str(getattr(exc, "detail", exc))})
    return {"accepted": accepted, "duplicates": duplicates, "errors": errors}


def serialize_history_item(item, user, request=None) -> dict:
    from scoring.services import get_user_language

    payload = {
        "id": str(item.id),
        "barcode": item.barcode,
        "source": item.source,
        "scanned_at": item.scanned_at,
        "product": None,
    }
    if item.product_id is not None:
        payload["product"] = build_product_payload(
            item.product,
            profile=get_user_profile_dict(user),
            request=request,
            language=get_user_language(user),
        )
    return payload


def serialize_favorite(favorite: Favorite, user, request=None) -> dict:
    from scoring.services import get_user_language

    return {
        "id": str(favorite.id),
        "created_at": favorite.created_at,
        "product": build_product_payload(
            favorite.product,
            profile=get_user_profile_dict(user),
            request=request,
            language=get_user_language(user),
        ),
    }


def serialize_shopping_item(item, request=None) -> dict:
    product = None
    if item.product_id is not None:
        from scoring.services import get_quality_payload

        product = {
            "id": str(item.product.id),
            "name": item.product.name,
            "brand": item.product.brand,
            "barcode": item.product.barcode,
            "quality": get_quality_payload(item.product),
            "image_urls": item.product.image_urls,
        }
    return {
        "id": str(item.id),
        "product_id": str(item.product_id) if item.product_id else None,
        "product": product,
        "custom_name": item.custom_name,
        "quantity": item.quantity,
        "checked": item.checked,
        "created_at": item.created_at,
    }


def favorite_or_404(user, product_id) -> Favorite:
    favorite = Favorite.objects.filter(user=user, product_id=product_id).select_related("product").first()
    if favorite is None:
        raise not_found("NOT_FOUND", "Favorito não encontrado.")
    return favorite
