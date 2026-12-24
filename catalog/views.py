from __future__ import annotations

import uuid

from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsRegisteredUser
from accounts.services import normalize_profile_payload
from catalog.codes import canonical_additive_code
from catalog.models import Additive, Product
from catalog.services import (
    ALLOWED_ALTERNATIVE_FILTERS,
    alternatives_for,
    build_product_payload,
    get_product_or_404,
    queue_status_for_ean,
    resolve_by_barcode,
    search_products,
)
from core.exceptions import DomainError, premium_required, product_not_found, validation_error
from core.pagination import StandardPagination
from scoring.services import (
    evaluate_product,
    get_user_language,
    get_user_profile_dict,
    normalize_language,
)
from subscriptions.services import has_entitlement


class BarcodeView(APIView):
    """Scan entry point: public payload without token, full payload + history with token."""

    permission_classes = [AllowAny]

    def get(self, request, ean, *args, **kwargs):
        product = resolve_by_barcode(ean)
        if product is None:
            raise product_not_found(queue_status_for_ean(ean))

        user = None
        if getattr(request, "auth", None) is not None:
            user = User.objects.filter(firebase_uid=request.firebase_uid, is_active=True).first()

        if user is not None:
            profile = get_user_profile_dict(user)
            payload = build_product_payload(
                product, profile=profile, request=request, language=get_user_language(user)
            )
            from library.services import record_scan

            record_scan(user, product.barcode, source="scan", product=product)
            return Response(payload, status=status.HTTP_200_OK)

        payload = build_product_payload(product, include_personal=False, request=request)
        return Response(payload, status=status.HTTP_200_OK)


def _anonymous_scoring_profile(body: dict) -> dict:
    from profiles import catalog as profile_catalog
    from profiles.services import derive_legacy_profile_fields
    from profiles.validators import validate_answers
    from scoring.services import normalize_profile_dict

    raw_profile = body.get("profile") if isinstance(body.get("profile"), dict) else body
    if not isinstance(raw_profile, dict):
        raw_profile = {}
    raw_answers = body.get("answers") if "answers" in body else raw_profile.get("answers")
    has_typed_quiz = any(
        key in raw_profile for key in ("goals", "behavior", "priorities", "intolerances", "preferences")
    ) or isinstance(raw_profile.get("restrictions"), dict)

    if raw_answers is not None or has_typed_quiz:
        if raw_answers is None:
            answers = {
                key: raw_profile.get(key)
                for key in ("goals", "behavior", "priorities", "context")
                if key in raw_profile
            }
            if isinstance(raw_profile.get("restrictions"), dict):
                answers["restrictions"] = raw_profile.get("restrictions")
            elif any(raw_profile.get(key) for key in ("allergies", "intolerances", "preferences")):
                answers["restrictions"] = {
                    group: raw_profile.get(group) or []
                    for group in ("allergies", "intolerances", "preferences")
                }
            raw_answers = answers
        canonical = validate_answers(raw_answers)
        profile = derive_legacy_profile_fields(canonical)
        profile["quiz_version"] = raw_profile.get("quiz_version") or profile_catalog.PROFILES_VERSION
        if raw_profile.get("avoid_additives"):
            profile["avoid_additives"] = normalize_profile_payload(
                {"avoid_additives": raw_profile.get("avoid_additives")}
            )["avoid_additives"]
        return normalize_profile_dict(profile)
    return normalize_profile_payload(raw_profile)


class ForYouAnonView(APIView):
    """Stateless personalization for users before account creation."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request, ean, *args, **kwargs):
        payload = request.data if isinstance(request.data, dict) else {}
        profile = _anonymous_scoring_profile(payload)
        language = normalize_language(
            payload.get("language") or request.headers.get("Accept-Language") or "pt-BR"
        )
        product = resolve_by_barcode(ean)
        if product is None:
            raise product_not_found(queue_status_for_ean(ean))
        evaluation = evaluate_product(product, profile, language=language)
        return Response(
            {"for_you": evaluation["for_you"], "safety": evaluation["safety"]},
            status=status.HTTP_200_OK,
        )


class ProductDetailView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, product_id, *args, **kwargs):
        product = get_product_or_404(product_id)
        payload = build_product_payload(
            product,
            profile=get_user_profile_dict(request.user),
            request=request,
            language=get_user_language(request.user),
        )
        return Response(payload, status=status.HTTP_200_OK)


class ProductIngredientsView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, product_id, *args, **kwargs):
        product = get_product_or_404(product_id)
        return Response(
            {
                "id": str(product.id),
                "name": product.name,
                "ingredients": product.ingredients,
                "ingredients_text": product.ingredients_text,
                "additives": [item.code for item in product.additives.all()],
                "allergens_present": product.allergens_present,
                "traces": product.traces,
            },
            status=status.HTTP_200_OK,
        )


class AdditiveDetailView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, code, *args, **kwargs):
        canonical = canonical_additive_code(code)
        additive = Additive.objects.filter(code=canonical).first() if canonical else None
        if additive is None:
            raise DomainError("Aditivo não encontrado.", code="ADDITIVE_NOT_FOUND", status_code=status.HTTP_404_NOT_FOUND)
        return Response(
            {
                "code": additive.code,
                "name": additive.name,
                "aliases": additive.aliases,
                "function": additive.function,
                "description": additive.description,
                "risk_level": additive.risk_level,
                "sources": additive.sources,
            },
            status=status.HTTP_200_OK,
        )


class AlternativesView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, product_id, *args, **kwargs):
        product = get_product_or_404(product_id)
        filters: list[str] = []
        for raw in request.query_params.getlist("filter"):
            for item in raw.split(","):
                value = item.strip().lower()
                if value and value not in filters:
                    filters.append(value)
        unknown = [item for item in filters if item not in ALLOWED_ALTERNATIVE_FILTERS]
        if unknown:
            raise validation_error("Filtro inválido.", {"filter": [f"Filtros aceitos: {', '.join(sorted(ALLOWED_ALTERNATIVE_FILTERS))}."]})
        if filters and not has_entitlement(request.user, "advanced_filters"):
            raise premium_required()
        profile = get_user_profile_dict(request.user)
        language = get_user_language(request.user)
        results = alternatives_for(product, profile, filters=filters, language=language)
        items = []
        for result in results:
            item = build_product_payload(result["product"], profile=profile, request=request, language=language)
            item["quality"] = {"score": result["quality"], "label": item["quality"]["label"]}
            item["for_you"] = result["for_you"]
            item["safety"] = result["safety"]
            items.append(item)
        return Response({"results": items}, status=status.HTTP_200_OK)


class CompareView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        raw_ids = [item.strip() for item in request.query_params.get("ids", "").split(",") if item.strip()]
        if not 2 <= len(raw_ids) <= 4:
            raise validation_error("Informe de 2 a 4 ids.", {"ids": ["Informe de 2 a 4 produtos."]})
        parsed_ids = []
        for raw in raw_ids:
            try:
                parsed_ids.append(uuid.UUID(raw))
            except ValueError as exc:
                raise validation_error("ID inválido.", {"ids": [f"UUID inválido: {raw}"]}) from exc
        products = {
            product.id: product
            for product in Product.objects.filter(pk__in=parsed_ids, status=Product.STATUS_PUBLISHED)
            .select_related("score")
            .prefetch_related("additives")
        }
        if len(products) != len(parsed_ids):
            raise product_not_found("none")
        profile = get_user_profile_dict(request.user)
        language = get_user_language(request.user)
        results = [
            build_product_payload(products[product_id], profile=profile, request=request, language=language)
            for product_id in parsed_ids
        ]
        return Response({"results": results}, status=status.HTTP_200_OK)


class SearchView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        q = str(request.query_params.get("q") or "").strip()
        category = str(request.query_params.get("category") or "").strip()
        profile = get_user_profile_dict(request.user)
        language = get_user_language(request.user)
        queryset = search_products(q, category, profile)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        items = [build_product_payload(product, profile=profile, request=request, language=language) for product in page]
        return paginator.get_paginated_response(items)
