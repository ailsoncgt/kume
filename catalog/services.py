from __future__ import annotations

import hashlib
import json

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils.text import slugify

from catalog.codes import InvalidBarcode, canonical_additive_code, normalize_barcode, normalize_off_tag
from catalog.models import (
    Additive,
    Product,
    ProductAdditive,
    ProductCategory,
    ProductSlugAlias,
    ProductSourceSnapshot,
)
from core.exceptions import product_not_found, validation_error
from core.services import emit_event
from core.tasks import enqueue

ALLOWED_ALTERNATIVE_FILTERS = {
    "more_protein",
    "less_sugar",
    "less_sodium",
    "fewer_additives",
    "less_calories",
}


def build_share_url(product) -> str:
    return f"{settings.PUBLIC_SITE_URL}/p/{product.slug}-{product.id}"


def _unique_slug(base: str, exclude_id=None) -> str:
    base = slugify(base)[:90].strip("-") or "produto"
    candidate = base
    suffix = 2
    while True:
        qs = Product.objects.filter(slug=candidate)
        if exclude_id:
            qs = qs.exclude(pk=exclude_id)
        if not qs.exists() and not ProductSlugAlias.objects.filter(slug=candidate).exists():
            return candidate
        candidate = f"{base}-{suffix}"[:120]
        suffix += 1


def _set_slug(product: Product) -> None:
    base = f"{product.name} {product.brand}".strip()
    new_slug = _unique_slug(base, exclude_id=product.pk)
    if product.pk and product.slug and product.slug != new_slug:
        ProductSlugAlias.objects.update_or_create(slug=product.slug, defaults={"product": product})
    product.slug = new_slug


def _ingredients_payload(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    cleaned = []
    for index, item in enumerate(raw, start=1):
        if isinstance(item, dict):
            text = str(item.get("text") or "").strip()
            if text:
                cleaned.append(
                    {
                        "position": int(item.get("position") or index),
                        "text": text,
                        "is_additive": bool(item.get("is_additive", False)),
                    }
                )
        elif isinstance(item, str) and item.strip():
            cleaned.append({"position": index, "text": item.strip(), "is_additive": False})
    return cleaned


def _string_list(value) -> list[str]:
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        text = str(item).strip()
        if text and text not in result:
            result.append(text)
    return result


def get_or_create_additive(code: str, defaults: dict | None = None) -> Additive:
    canonical = canonical_additive_code(code) or str(code)
    additive, _ = Additive.objects.get_or_create(
        code=canonical,
        defaults={"name": f"Aditivo {canonical}", "aliases": [str(code)], **(defaults or {})},
    )
    return additive


@transaction.atomic
def ingest_mapped_product(
    canonical: dict,
    *,
    source_name: str = "Open Food Facts",
    source_url: str = "",
    raw_source: dict | None = None,
) -> Product:
    from scoring.services import compute_and_store_quality

    barcode = normalize_barcode(canonical.get("barcode"))
    product = Product.objects.filter(barcode=barcode).first()
    is_new = product is None
    if is_new:
        product = Product(barcode=barcode)
    product.barcode_display = str(canonical.get("barcode_display") or barcode)
    product.name = str(canonical.get("name") or product.name or "Produto sem nome")[:300]
    product.brand = str(canonical.get("brand") or "")[:200]
    product.quantity = str(canonical.get("quantity") or "")[:100]
    product.ingredients_text = str(canonical.get("ingredients_text") or "")
    product.ingredients = _ingredients_payload(canonical.get("ingredients"))
    product.allergens_present = [tag.lower() for tag in _string_list(canonical.get("allergens"))]
    product.traces = [tag.lower() for tag in _string_list(canonical.get("traces"))]
    product.nutrition = canonical.get("nutrition") if isinstance(canonical.get("nutrition"), dict) else {}
    product.attributes = canonical.get("attributes") if isinstance(canonical.get("attributes"), dict) else {}
    product.image_urls = _string_list(canonical.get("image_urls"))
    product.source_name = source_name
    product.source_url = source_url[:500]
    product.source_updated_at = canonical.get("source_updated_at")
    product.raw_source = raw_source if isinstance(raw_source, dict) else {}
    product.status = Product.STATUS_PUBLISHED
    if is_new:
        product.slug = _unique_slug(f"{product.name} {product.brand}")
    else:
        _set_slug(product)
        product.data_version += 1
    product.save()

    # categories (matched by OFF tag; unknown tags are ignored until curated)
    off_tags = _string_list(canonical.get("categories_tags"))
    if off_tags:
        from content.models import Category

        off_tag_set = set(off_tags)
        matched_ids = set()
        for category in Category.objects.filter(is_active=True):
            normalized_category_tags = {normalize_off_tag(tag) for tag in (category.off_tags or [])}
            if normalized_category_tags & off_tag_set:
                matched_ids.add(category.id)
        for category_id in matched_ids:
            ProductCategory.objects.get_or_create(product=product, category_id=category_id)

    # additives
    additive_codes = [canonical_additive_code(code) for code in _string_list(canonical.get("additives"))]
    for code in additive_codes:
        if not code:
            continue
        additive = get_or_create_additive(code)
        ProductAdditive.objects.get_or_create(product=product, additive=additive)

    snapshot_hash = hashlib.sha256(json.dumps(canonical, default=str, sort_keys=True).encode()).hexdigest()
    ProductSourceSnapshot.objects.create(
        product=product,
        source=source_name,
        source_updated_at=canonical.get("source_updated_at"),
        payload_hash=snapshot_hash,
        raw_payload=raw_source if isinstance(raw_source, dict) else {},
    )
    compute_and_store_quality(product)
    from library.models import ScanHistoryItem

    ScanHistoryItem.objects.filter(barcode=product.barcode, product__isnull=True).update(product=product)
    emit_event(
        "product.published" if is_new else "product.updated",
        {"product_id": str(product.id), "barcode": product.barcode},
        aggregate_type="product",
        aggregate_id=str(product.id),
    )
    return product


def fetch_and_ingest_off(ean: str, *, enqueue_on_failure: bool = True) -> Product | None:
    if not settings.OFF_ENABLED:
        return None
    from integrations.openfoodfacts.client import (
        OFFNotFound,
        OFFRateLimited,
        OFFUnavailable,
        fetch_product,
    )
    from integrations.openfoodfacts.mapper import map_off_product

    try:
        raw = fetch_product(ean)
    except OFFNotFound:
        return None
    except (OFFRateLimited, OFFUnavailable):
        if enqueue_on_failure:
            from catalog.tasks import fetch_off_product

            enqueue(fetch_off_product, ean)
        return None
    except Exception:
        return None
    try:
        canonical = map_off_product(raw, ean_hint=ean)
    except (ValueError, InvalidBarcode):
        return None
    return ingest_mapped_product(
        canonical,
        source_name="Open Food Facts",
        source_url=f"{settings.OFF_API_BASE_URL}/product/{canonical['barcode']}",
        raw_source={"product": raw, "source": "Open Food Facts"},
    )


def get_product_by_barcode(ean: str) -> Product | None:
    try:
        barcode = normalize_barcode(ean)
    except InvalidBarcode as exc:
        raise validation_error(str(exc), {"ean": [str(exc)]}) from exc
    return Product.objects.filter(barcode=barcode, status=Product.STATUS_PUBLISHED).select_related("score").first()


def resolve_by_barcode(ean: str) -> Product | None:
    try:
        barcode = normalize_barcode(ean)
    except InvalidBarcode as exc:
        raise validation_error(str(exc), {"ean": [str(exc)]}) from exc
    product = Product.objects.filter(barcode=barcode, status=Product.STATUS_PUBLISHED).select_related("score").first()
    if product is not None:
        return product
    if settings.OFF_ENABLED:
        return fetch_and_ingest_off(barcode)
    return None


def get_queue_status(barcode: str) -> str:
    from contributions.models import ProductRequest, Submission

    request = ProductRequest.objects.filter(barcode=barcode).first()
    if request is not None:
        if request.status == ProductRequest.STATUS_QUEUED:
            return "queued"
        if request.status == ProductRequest.STATUS_IN_REVIEW:
            return "in_review"
    if Submission.objects.filter(barcode=barcode, status__in=["processing", "in_review", "escalated"]).exists():
        return "in_review"
    return "none"


def queue_status_for_ean(ean: str) -> str:
    try:
        barcode = normalize_barcode(ean)
    except InvalidBarcode:
        return "none"
    return get_queue_status(barcode)


def get_product_or_404(product_id, *, include_unpublished: bool = False) -> Product:
    qs = Product.objects.select_related("score").prefetch_related("additives")
    if not include_unpublished:
        qs = qs.filter(status=Product.STATUS_PUBLISHED)
    product = qs.filter(pk=product_id).first()
    if product is None:
        raise product_not_found("none")
    return product


def build_product_payload(
    product, *, profile=None, request=None, include_personal: bool | None = None, language: str = "pt-BR"
) -> dict:
    from scoring.services import evaluate_product, get_quality_payload, get_user_profile_dict

    if include_personal is None:
        include_personal = profile is not None
    additives = [item.code for item in product.additives.all()]
    quality = get_quality_payload(product)
    payload = {
        "id": str(product.id),
        "barcode": product.barcode,
        "name": product.name,
        "brand": product.brand,
        "quantity": product.quantity,
        "quality": quality,
        "share_url": build_share_url(product),
        "source": {
            "name": product.source_name,
            "updated_at": product.source_updated_at,
        },
        "ingredients": product.ingredients,
        "ingredients_text": product.ingredients_text,
        "additives": additives,
        "allergens_present": product.allergens_present,
        "image_urls": product.image_urls,
    }
    if include_personal:
        if profile is None:
            raise ValueError("profile obrigatório quando include_personal=True")
        evaluation = evaluate_product(
            product,
            profile if isinstance(profile, dict) else get_user_profile_dict(profile),
            language=language,
        )
        payload["for_you"] = evaluation["for_you"]
        payload["safety"] = evaluation["safety"]
    return payload


def _product_nutrition_value(product, key: str):
    nutrition = product.nutrition if isinstance(product.nutrition, dict) else {}
    try:
        value = nutrition.get(key)
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def alternatives_for(
    product, profile, filters: list[str] | None = None, limit: int = 10, language: str = "pt-BR"
) -> list:
    from scoring.services import compute_and_store_quality, evaluate_product

    filters = filters or []
    current_score_obj = getattr(product, "score", None) or compute_and_store_quality(product)
    current_quality = current_score_obj.quality_score
    category_ids = list(product.categories.values_list("id", flat=True))
    if not category_ids:
        return []
    qs = (
        Product.objects.filter(status=Product.STATUS_PUBLISHED, categories__in=category_ids)
        .exclude(pk=product.pk)
        .distinct()
        .select_related("score")
        .prefetch_related("additives")
    )
    current_protein = _product_nutrition_value(product, "proteins_100g")
    current_sugar = _product_nutrition_value(product, "sugars_100g")
    current_salt = _product_nutrition_value(product, "salt_100g")
    current_kcal = _product_nutrition_value(product, "energy_kcal_100g")
    current_additives = len(list(product.additives.all()))
    results = []
    for candidate in qs[:200]:
        score_obj = getattr(candidate, "score", None) or compute_and_store_quality(candidate)
        if current_quality is not None:
            if score_obj.quality_score is None or score_obj.quality_score <= current_quality:
                continue
        elif score_obj.quality_score is None:
            continue
        if "more_protein" in filters:
            protein = _product_nutrition_value(candidate, "proteins_100g")
            if current_protein is None or protein is None or protein <= current_protein:
                continue
        if "less_sugar" in filters:
            sugar = _product_nutrition_value(candidate, "sugars_100g")
            if current_sugar is None or sugar is None or sugar >= current_sugar:
                continue
        if "less_sodium" in filters:
            salt = _product_nutrition_value(candidate, "salt_100g")
            if current_salt is None or salt is None or salt >= current_salt:
                continue
        if "less_calories" in filters:
            kcal = _product_nutrition_value(candidate, "energy_kcal_100g")
            if current_kcal is None or kcal is None or kcal >= current_kcal:
                continue
        if "fewer_additives" in filters:
            if len(list(candidate.additives.all())) >= current_additives:
                continue
        evaluation = evaluate_product(candidate, profile, language=language)
        if evaluation["safety"]["status"] == "alert":
            continue
        if evaluation["for_you"]["label"] == "avoid":
            continue
        results.append(
            {
                "product": candidate,
                "quality": score_obj.quality_score,
                "for_you": evaluation["for_you"],
                "safety": evaluation["safety"],
            }
        )
    results.sort(key=lambda item: (-(item["quality"] or 0), -item["for_you"]["percent"], item["product"].name))
    return results[:limit]


def search_products(q: str, category_slug: str, profile) -> list[dict]:
    qs = Product.objects.filter(status=Product.STATUS_PUBLISHED).select_related("score").prefetch_related("additives")
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(brand__icontains=q))
    if category_slug:
        qs = qs.filter(categories__slug=category_slug).distinct()
    qs = qs.order_by("name")
    return qs
