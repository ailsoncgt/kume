from __future__ import annotations

import uuid

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsRegisteredUser, IsStaff
from catalog.codes import canonical_additive_code
from catalog.models import Product, ProductAdditive
from catalog.services import (
    _set_slug,
    build_product_payload,
    get_or_create_additive,
    get_product_or_404,
)
from contributions import services as contribution_services
from contributions.models import ProductRequest, Submission
from core.exceptions import not_found, validation_error
from core.pagination import StandardPagination
from core.services import emit_event, log_audit
from scoring.services import compute_and_store_quality, get_user_profile_dict


def _parse_uuid(value, field="id"):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError) as exc:
        raise validation_error(f"`{field}` inválido.", {field: ["UUID esperado."]}) from exc


class AdminRequestsView(APIView):
    permission_classes = [IsRegisteredUser, IsStaff]

    def get(self, request, *args, **kwargs):
        queryset = ProductRequest.objects.all()
        wanted_status = str(request.query_params.get("status") or "").strip()
        if wanted_status:
            queryset = queryset.filter(status=wanted_status)
        sort = str(request.query_params.get("sort") or "").strip().lower()
        if sort == "demand":
            queryset = queryset.order_by("-demand_count", "-created_at")
        else:
            queryset = queryset.order_by("-created_at")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        items = []
        for item in page:
            data = contribution_services.serialize_request(item)
            data["subscribers"] = item.subscriptions.count()
            items.append(data)
        return paginator.get_paginated_response(items)


class AdminSubmissionDetailView(APIView):
    permission_classes = [IsRegisteredUser, IsStaff]

    def get(self, request, submission_id, *args, **kwargs):
        submission = (
            Submission.objects.select_related("user", "product")
            .prefetch_related("photos", "reviews", "extraction")
            .filter(pk=submission_id)
            .first()
        )
        if submission is None:
            raise not_found("NOT_FOUND", "Submissão não encontrada.")
        return Response(contribution_services.serialize_submission_admin(submission, request), status=status.HTTP_200_OK)


class AdminSubmissionApproveView(APIView):
    permission_classes = [IsRegisteredUser, IsStaff]

    def post(self, request, submission_id, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        overrides = body.get("overrides") if isinstance(body.get("overrides"), dict) else None
        submission = contribution_services.approve_submission(submission_id, request.user, overrides=overrides)
        submission = Submission.objects.select_related("user", "product").prefetch_related("photos", "reviews").get(pk=submission.pk)
        return Response(contribution_services.serialize_submission_admin(submission, request), status=status.HTTP_200_OK)


class AdminSubmissionRejectView(APIView):
    permission_classes = [IsRegisteredUser, IsStaff]

    def post(self, request, submission_id, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        submission = contribution_services.reject_submission(submission_id, request.user, body.get("reason"))
        submission = Submission.objects.select_related("user", "product").prefetch_related("photos", "reviews").get(pk=submission.pk)
        return Response(contribution_services.serialize_submission_admin(submission, request), status=status.HTTP_200_OK)


class AdminProductPatchView(APIView):
    permission_classes = [IsRegisteredUser, IsStaff]

    def patch(self, request, product_id, *args, **kwargs):
        product = get_product_or_404(product_id, include_unpublished=True)
        body = request.data if isinstance(request.data, dict) else {}
        if not body:
            raise validation_error("Nenhum campo para atualizar.")
        if "barcode" in body:
            raise validation_error("O barcode não pode ser alterado.", {"barcode": ["Identidade imutável do produto."]})

        string_fields = ("name", "brand", "quantity", "ingredients_text")
        list_fields = ("ingredients", "allergens_present", "traces", "image_urls")
        dict_fields = ("nutrition", "attributes")
        errors: dict = {}

        cleaned: dict = {}
        for field in string_fields:
            if field in body:
                if not isinstance(body[field], str):
                    errors[field] = ["Texto esperado."]
                else:
                    cleaned[field] = body[field]
        for field in list_fields:
            if field in body:
                if not isinstance(body[field], list):
                    errors[field] = ["Lista esperada."]
                else:
                    if field == "allergens_present" or field == "traces":
                        cleaned[field] = [str(item).strip().lower() for item in body[field] if str(item).strip()]
                    else:
                        cleaned[field] = body[field]
        for field in dict_fields:
            if field in body:
                if not isinstance(body[field], dict):
                    errors[field] = ["Objeto esperado."]
                else:
                    cleaned[field] = body[field]
        if "status" in body:
            allowed_status = {choice for choice, _ in Product.STATUS_CHOICES}
            if body["status"] not in allowed_status:
                errors["status"] = [f"Use: {', '.join(sorted(allowed_status))}."]
            else:
                cleaned["status"] = body["status"]
        if "additives" in body:
            if not isinstance(body["additives"], list):
                errors["additives"] = ["Lista de códigos esperada."]
            else:
                cleaned["additives"] = [canonical_additive_code(item) for item in body["additives"] if canonical_additive_code(item)]
        if errors:
            raise validation_error("Dados inválidos.", errors)

        with transaction.atomic():
            before = {
                "name": product.name,
                "brand": product.brand,
                "quantity": product.quantity,
                "status": product.status,
                "slug": product.slug,
                "data_version": product.data_version,
            }
            slug_source_changed = False
            for field, value in cleaned.items():
                if field in ("additives",):
                    continue
                if field in ("name", "brand") and getattr(product, field) != value:
                    slug_source_changed = True
                setattr(product, field, value)
            if "status" in cleaned and cleaned["status"] == Product.STATUS_PUBLISHED and product.published_at is None:
                product.published_at = timezone.now()
            product.data_version += 1
            if slug_source_changed:
                _set_slug(product)
            product.save()
            if "additives" in cleaned:
                product.additives.clear()
                for code in cleaned["additives"]:
                    additive = get_or_create_additive(code)
                    ProductAdditive.objects.get_or_create(product=product, additive=additive)
            compute_and_store_quality(product)
            product.refresh_from_db()
            emit_event(
                "product.updated",
                {"product_id": str(product.id), "by": "admin"},
                aggregate_type="product",
                aggregate_id=str(product.id),
            )
            log_audit(request.user, "product.updated", "product", product.id, before=before, after=cleaned)
        product = Product.objects.select_related("score").prefetch_related("additives").get(pk=product.pk)
        payload = build_product_payload(product, profile=get_user_profile_dict(request.user), request=request)
        return Response(payload, status=status.HTTP_200_OK)


class AdminSanctionView(APIView):
    permission_classes = [IsRegisteredUser, IsStaff]

    def post(self, request, user_id, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        sanction_type = str(body.get("type") or "").strip().lower()
        reason = str(body.get("reason") or "").strip()
        errors = {}
        if sanction_type not in {"spam", "fake_product"}:
            errors["type"] = ["Use spam ou fake_product."]
        if not reason:
            errors["reason"] = ["Informe o motivo."]
        if errors:
            raise validation_error("Dados inválidos.", errors)
        user = User.objects.filter(pk=user_id).first()
        if user is None:
            raise not_found("USER_NOT_FOUND", "Usuário não encontrado.")
        before = {"review_suspended": user.review_suspended}
        user.review_suspended = True
        user.sanction_reason = f"[{sanction_type}] {reason}"[:2000]
        user.sanctioned_at = timezone.now()
        user.save(update_fields=["review_suspended", "sanction_reason", "sanctioned_at", "updated_at"])
        log_audit(request.user, "user.sanctioned", "user", user.id, before=before, after={"review_suspended": True}, metadata={"type": sanction_type, "reason": reason})
        return Response(
            {"id": str(user.id), "review_suspended": True, "reason": user.sanction_reason},
            status=status.HTTP_200_OK,
        )
