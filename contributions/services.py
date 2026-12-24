from __future__ import annotations

import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import status

from catalog.codes import InvalidBarcode, normalize_barcode
from catalog.models import Product
from catalog.services import ingest_mapped_product
from contributions.models import (
    ProductCorrection,
    ProductRequest,
    RequestSubscription,
    ReviewAction,
    Submission,
    SubmissionExtraction,
    SubmissionPhoto,
    UploadTicket,
)
from core.exceptions import DomainError, conflict, not_found, validation_error
from core.services import emit_event, log_audit
from core.tasks import enqueue
from integrations.storage import media_url, object_exists, publish_object, save_bytes
from ledger.models import LedgerEntry
from ledger.services import award_points

SUBMISSION_APPROVED_POINTS = 100
REVIEW_POINTS = 20
ALLERGEN_FIELDS = {"allergens", "allergens_present", "traces"}


def _normalize_barcode_or_error(raw) -> str:
    try:
        return normalize_barcode(raw)
    except InvalidBarcode as exc:
        raise validation_error(str(exc), {"barcode": [str(exc)]}) from exc


def serialize_request(request: ProductRequest) -> dict:
    return {
        "id": str(request.id),
        "barcode": request.barcode,
        "status": request.status,
        "demand_count": request.demand_count,
        "fulfilled_product_id": str(request.fulfilled_product_id) if request.fulfilled_product_id else None,
    }


def create_or_get_request(user, raw_barcode):
    barcode = _normalize_barcode_or_error(raw_barcode)
    product = Product.objects.filter(barcode=barcode, status=Product.STATUS_PUBLISHED).select_related("score").first()
    if product is not None:
        return (
            {
                "code": "PRODUCT_ALREADY_EXISTS",
                "detail": "Este produto já está cadastrado no Kume.",
                "product_id": str(product.id),
                "barcode": barcode,
            },
            status.HTTP_200_OK,
            False,
        )

    with transaction.atomic():
        request = ProductRequest.objects.select_for_update().filter(barcode=barcode).first()
        if request is None:
            request = ProductRequest.objects.create(barcode=barcode, status=ProductRequest.STATUS_QUEUED, demand_count=1)
            RequestSubscription.objects.create(user=user, request=request)
            payload = serialize_request(request)
            payload["already_queued"] = False
            payload["detail"] = "Produto enfileirado para análise da equipe."
            emit_event(
                "request.created",
                {"request_id": str(request.id), "barcode": barcode, "user_id": str(user.id)},
                aggregate_type="product_request",
                aggregate_id=str(request.id),
            )
            return payload, status.HTTP_201_CREATED, True

        subscription, created = RequestSubscription.objects.get_or_create(user=user, request=request)
        if created:
            ProductRequest.objects.filter(pk=request.pk).update(demand_count=F("demand_count") + 1)
            request.refresh_from_db(fields=["demand_count"])
        return (
            {
                "code": "already_queued",
                "detail": "A equipe já foi informada, em breve iremos adicionar o produto",
                "already_queued": True,
                **serialize_request(request),
            },
            status.HTTP_200_OK,
            False,
        )


def subscribe_to_request(user, raw_barcode):
    barcode = _normalize_barcode_or_error(raw_barcode)
    with transaction.atomic():
        request = ProductRequest.objects.select_for_update().filter(barcode=barcode).first()
        if request is None:
            raise not_found("NOT_FOUND", "Pedido de produto não encontrado.")
        subscription, created = RequestSubscription.objects.get_or_create(user=user, request=request)
        if created:
            ProductRequest.objects.filter(pk=request.pk).update(demand_count=F("demand_count") + 1)
            request.refresh_from_db(fields=["demand_count"])
        payload = {
            "request_id": str(request.id),
            "barcode": request.barcode,
            "subscribed": True,
            "created": created,
            "demand_count": request.demand_count,
        }
        return payload, status.HTTP_201_CREATED if created else status.HTTP_200_OK


def unsubscribe_from_request(user, raw_barcode) -> None:
    barcode = _normalize_barcode_or_error(raw_barcode)
    with transaction.atomic():
        subscription = RequestSubscription.objects.select_related("request").select_for_update().filter(
            user=user, request__barcode=barcode
        ).first()
        if subscription is None:
            return
        request_id = subscription.request_id
        subscription.delete()
        ProductRequest.objects.filter(pk=request_id, demand_count__gt=0).update(demand_count=F("demand_count") - 1)


def _allowed_content_types():
    return {"image/jpeg", "image/jpg", "image/png", "image/webp"}


def create_upload_tickets(user, raw_barcode, photos, request=None) -> list[dict]:
    barcode = _normalize_barcode_or_error(raw_barcode)
    if not isinstance(photos, list) or not photos:
        raise validation_error("Informe ao menos uma foto.", {"photos": ["Lista de fotos obrigatória."]})
    now = timezone.now()
    expires_at = now + timedelta(seconds=settings.UPLOAD_URL_TTL_SECONDS)
    results = []
    kinds = {kind for kind, _ in UploadTicket.KIND_CHOICES}
    for item in photos:
        if not isinstance(item, dict):
            raise validation_error("Foto inválida.", {"photos": ["Objeto esperado."]})
        kind = str(item.get("kind") or "").strip().lower()
        content_type = str(item.get("content_type") or "image/jpeg").strip().lower()
        if kind not in kinds:
            raise validation_error("Tipo de foto inválido.", {"photos": [f"Use: {', '.join(sorted(kinds))}."]})
        if content_type not in _allowed_content_types():
            raise validation_error("Content-Type inválido.", {"photos": ["Use JPEG, PNG ou WebP."]})
        ticket_id = uuid.uuid4()
        object_key = f"submissions/{user.id}/{ticket_id}/{kind}"
        ticket = UploadTicket.objects.create(
            id=ticket_id,
            user=user,
            barcode=barcode,
            kind=kind,
            content_type=content_type,
            object_key=object_key,
            expires_at=expires_at,
        )
        path = f"/submissions/upload-local/{ticket.id}/"
        upload_url = request.build_absolute_uri(path) if request is not None else path
        results.append(
            {
                "id": str(ticket.id),
                "kind": kind,
                "object_key": object_key,
                "upload_url": upload_url,
                "expires_at": ticket.expires_at,
                "headers": {"Content-Type": ticket.content_type},
            }
        )
    return results


def receive_local_upload(ticket_id, request) -> UploadTicket:
    ticket = UploadTicket.objects.filter(pk=ticket_id).first()
    if ticket is None:
        raise not_found("NOT_FOUND", "Ticket de upload não encontrado.")
    if ticket.consumed_at is not None:
        raise validation_error("Ticket já utilizado.", {"ticket": ["Upload já consumido."]})
    now = timezone.now()
    if ticket.expires_at <= now:
        raise validation_error("Ticket expirado.", {"ticket": ["Gere uma nova URL de upload."]})
    if hasattr(request, "FILES") and "file" in request.FILES:
        content = request.FILES["file"].read()
    else:
        content = request.body or b""
    if not content:
        raise validation_error("Arquivo vazio.", {"file": ["Envie a imagem no corpo."]})
    max_bytes = settings.SUBMISSION_PHOTO_MAX_SIZE_MB * 1024 * 1024
    if len(content) > max_bytes:
        raise validation_error("Arquivo muito grande.", {"file": [f"Máximo de {settings.SUBMISSION_PHOTO_MAX_SIZE_MB} MB."]})
    save_bytes(ticket.object_key, content, content_type=ticket.content_type)
    ticket.uploaded_at = now
    ticket.save(update_fields=["uploaded_at", "updated_at"])
    return ticket


def run_extraction(submission_id) -> Submission | None:
    from integrations.ai.extractor import extract_product

    submission = Submission.objects.filter(pk=submission_id).first()
    if submission is None or submission.status != Submission.STATUS_PROCESSING:
        return submission
    started = timezone.now()
    photos = list(submission.photos.all())
    try:
        result = extract_product(
            submission.barcode,
            [
                {"kind": photo.kind, "object_key": photo.object_key, "content_type": photo.content_type}
                for photo in photos
            ],
        )
    except Exception as exc:
        SubmissionExtraction.objects.update_or_create(
            submission=submission,
            defaults={
                "provider": settings.AI_PROVIDER,
                "status": "failed",
                "error": str(exc)[:2000],
            },
        )
        submission.status = Submission.STATUS_ESCALATED
        submission.save(update_fields=["status", "updated_at"])
        return submission

    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    confidence = result.get("confidence") if isinstance(result.get("confidence"), dict) else {}
    SubmissionExtraction.objects.update_or_create(
        submission=submission,
        defaults={
            "provider": str(result.get("provider") or settings.AI_PROVIDER),
            "model": str(result.get("model") or ""),
            "status": "completed",
            "parsed_data": data,
            "confidence": confidence,
            "raw_response": result.get("raw") if isinstance(result.get("raw"), dict) else {},
            "error": "",
            "latency_ms": int((timezone.now() - started).total_seconds() * 1000),
        },
    )
    submission.extracted_data = data
    allergens_detected = bool(data.get("allergens")) or bool(data.get("traces"))
    low_confidence = any(isinstance(value, (int, float)) and value < 0.8 for value in confidence.values())
    submission.status = Submission.STATUS_ESCALATED if (allergens_detected or low_confidence) else Submission.STATUS_IN_REVIEW
    submission.save(update_fields=["extracted_data", "status", "updated_at"])
    emit_event(
        "submission.extraction_completed",
        {"submission_id": str(submission.id), "status": submission.status},
        aggregate_type="submission",
        aggregate_id=str(submission.id),
    )
    return submission


def create_submission(user, data: dict) -> Submission:
    if not isinstance(data, dict):
        raise validation_error()
    barcode = _normalize_barcode_or_error(data.get("barcode"))
    if Product.objects.filter(barcode=barcode, status=Product.STATUS_PUBLISHED).exists():
        raise conflict("Produto já publicado. Use uma correção.")
    photos = data.get("photos")
    if not isinstance(photos, list) or not photos:
        raise validation_error("Informe as fotos enviadas.", {"photos": ["Lista obrigatória."]})
    now = timezone.now()
    selected = []
    for item in photos:
        if not isinstance(item, dict):
            raise validation_error("Foto inválida.", {"photos": ["Objeto esperado."]})
        kind = str(item.get("kind") or "").strip().lower()
        object_key = str(item.get("object_key") or "").strip()
        ticket = UploadTicket.objects.filter(
            user=user,
            object_key=object_key,
            kind=kind,
            consumed_at__isnull=True,
        ).first()
        if ticket is None:
            raise validation_error(
                "Foto sem ticket de upload válido.",
                {"photos": [f"object_key inválido para {kind}."]},
            )
        if ticket.barcode != barcode:
            raise validation_error("Barcode diverge do ticket de upload.", {"photos": ["Barcode divergente."]})
        if ticket.expires_at <= now:
            raise validation_error("Ticket de upload expirado.", {"photos": ["Gere uma nova URL de upload."]})
        if not object_exists(ticket.object_key):
            raise validation_error("Upload ainda não recebido.", {"photos": [f"Envie o arquivo de {kind}."]})
        selected.append(ticket)
    if not any(ticket.kind == UploadTicket.KIND_FRONT for ticket in selected):
        raise validation_error("Foto da frente obrigatória.", {"photos": ["Envie a foto 'front'."]})

    with transaction.atomic():
        ticket_ids = [ticket.id for ticket in selected]
        if UploadTicket.objects.select_for_update().filter(id__in=ticket_ids, consumed_at__isnull=False).exists():
            raise validation_error("Ticket de upload já consumido.", {"photos": ["Gere novas URLs de upload."]})
        submission = Submission.objects.create(user=user, barcode=barcode, status=Submission.STATUS_PROCESSING)
        for ticket in selected:
            SubmissionPhoto.objects.create(
                submission=submission,
                kind=ticket.kind,
                object_key=ticket.object_key,
                content_type=ticket.content_type,
                size=0,
            )
            ticket.consumed_at = now
            ticket.save(update_fields=["consumed_at", "updated_at"])
        from contributions.tasks import extract_submission

        enqueue(extract_submission, str(submission.id))
    submission.refresh_from_db()
    return submission


def _notify_subscribers(product, submission_id):
    from notifications.services import notify_users

    subscriptions = list(
        RequestSubscription.objects.filter(request__barcode=product.barcode, notified_at__isnull=True).select_related("user")
    )
    if not subscriptions:
        return
    users = [subscription.user for subscription in subscriptions]
    notify_users(
        users,
        type="product_available",
        title="Produto disponível no Kume",
        body=f"{product.name} já está no Kume.",
        data={"product_id": str(product.id), "barcode": product.barcode},
        dedup_key_prefix=f"request_fulfilled:{submission_id}",
    )
    RequestSubscription.objects.filter(id__in=[subscription.id for subscription in subscriptions]).update(notified_at=timezone.now())


@transaction.atomic
def _publish_submission_locked(submission: Submission, actor, overrides: dict | None = None, decision: str = "approved"):
    if submission.status == Submission.STATUS_APPROVED:
        return submission
    if submission.status == Submission.STATUS_REJECTED:
        raise conflict("Contribuição já rejeitada.")
    extracted = dict(submission.extracted_data or {})
    if isinstance(overrides, dict) and overrides:
        extracted.update(overrides)
    image_urls = []
    for photo in submission.photos.all():
        public_key = publish_object(
            photo.object_key,
            public_key=f"products/{submission.barcode}/{photo.id}/{photo.kind}",
        )
        image_urls.append(media_url(public_key, public=True))
    canonical = {
        "barcode": submission.barcode,
        "name": extracted.get("name") or "Produto Submetido",
        "brand": extracted.get("brand") or "",
        "quantity": extracted.get("quantity") or "",
        "ingredients_text": extracted.get("ingredients_text") or "",
        "ingredients": extracted.get("ingredients") or [],
        "additives": extracted.get("additives") or [],
        "allergens": extracted.get("allergens") or extracted.get("allergens_present") or [],
        "traces": extracted.get("traces") or [],
        "nutrition": extracted.get("nutrition") or {},
        "attributes": extracted.get("attributes") or {},
        "image_urls": image_urls,
        "source_updated_at": timezone.now(),
    }
    product = ingest_mapped_product(
        canonical,
        source_name="Kume",
        raw_source={"submission_id": str(submission.id), "extracted_data": extracted},
    )
    submission.product = product
    submission.status = Submission.STATUS_APPROVED
    submission.decision = decision
    submission.extracted_data = extracted
    submission.reviewed_by = actor if getattr(actor, "is_authenticated", False) else None
    submission.reviewed_at = timezone.now()
    submission.save()

    request = ProductRequest.objects.select_for_update().filter(barcode=submission.barcode).first()
    if request is not None:
        request.status = ProductRequest.STATUS_FULFILLED
        request.fulfilled_product = product
        request.save(update_fields=["status", "fulfilled_product", "updated_at"])
        _notify_subscribers(product, submission.id)

    award_points(
        submission.user,
        SUBMISSION_APPROVED_POINTS,
        source=LedgerEntry.SOURCE_SUBMISSION_APPROVED,
        idempotency_key=f"submission_approved:{submission.id}",
        reference_type="submission",
        reference_id=str(submission.id),
        description="Contribuição aprovada",
        created_by=actor,
    )
    if actor is not None and getattr(actor, "pk", None) and actor.pk != submission.user_id:
        award_points(
            actor,
            REVIEW_POINTS,
            source=LedgerEntry.SOURCE_REVIEW,
            idempotency_key=f"review:{submission.id}:{actor.pk}",
            reference_type="submission",
            reference_id=str(submission.id),
            description="Revisão de contribuição",
            created_by=actor,
        )
    from notifications.services import notify_user

    notify_user(
        submission.user,
        type="submission_approved",
        title="Contribuição aprovada",
        body=f"Seu cadastro de {product.name} foi aprovado e já está no Kume.",
        data={"submission_id": str(submission.id), "product_id": str(product.id)},
        dedup_key=f"submission_approved_notification:{submission.id}",
    )
    emit_event(
        "submission.approved",
        {"submission_id": str(submission.id), "product_id": str(product.id), "barcode": product.barcode},
        aggregate_type="submission",
        aggregate_id=str(submission.id),
    )
    log_audit(
        actor,
        "submission.approved",
        "submission",
        submission.id,
        after={"product_id": str(product.id), "decision": decision},
    )
    return submission


def approve_submission(submission_id, actor, overrides: dict | None = None) -> Submission:
    with transaction.atomic():
        submission = Submission.objects.select_for_update().select_related("user").filter(pk=submission_id).first()
        if submission is None:
            raise not_found("NOT_FOUND", "Submissão não encontrada.")
        if submission.status == Submission.STATUS_APPROVED:
            return submission
        if submission.status == Submission.STATUS_REJECTED:
            raise conflict("Contribuição já rejeitada.")
        if overrides is not None and not isinstance(overrides, dict):
            raise validation_error("`overrides` deve ser um objeto.", {"overrides": ["Objeto esperado."]})
        submission = _publish_submission_locked(submission, actor, overrides=overrides, decision="approved")
        ReviewAction.objects.create(submission=submission, reviewer=actor, decision=ReviewAction.DECISION_APPROVE, corrections=overrides or {})
        return submission


def reject_submission(submission_id, actor, reason: str, decision: str = ReviewAction.DECISION_REJECT) -> Submission:
    if not isinstance(reason, str) or not reason.strip():
        raise validation_error("`reason` obrigatório.", {"reason": ["Informe o motivo da rejeição."]})
    with transaction.atomic():
        submission = Submission.objects.select_for_update().select_related("user").filter(pk=submission_id).first()
        if submission is None:
            raise not_found("NOT_FOUND", "Submissão não encontrada.")
        if submission.status == Submission.STATUS_APPROVED:
            raise conflict("Contribuição já aprovada.")
        if submission.status == Submission.STATUS_REJECTED:
            return submission
        submission.status = Submission.STATUS_REJECTED
        submission.decision = decision
        submission.rejection_reason = reason.strip()
        submission.reviewed_by = actor
        submission.reviewed_at = timezone.now()
        submission.save()
        ReviewAction.objects.create(submission=submission, reviewer=actor, decision=decision, note=reason.strip())
        from notifications.services import notify_user

        notify_user(
            submission.user,
            type="submission_rejected",
            title="Contribuição não aprovada",
            body=reason.strip()[:200],
            data={"submission_id": str(submission.id)},
            dedup_key=f"submission_rejected_notification:{submission.id}",
        )
        emit_event(
            "submission.rejected",
            {"submission_id": str(submission.id), "reason": reason.strip()},
            aggregate_type="submission",
            aggregate_id=str(submission.id),
        )
        log_audit(actor, "submission.rejected", "submission", submission.id, after={"reason": reason.strip()})
        return submission


def review_submission(reviewer, submission_id, decision: str, corrections: dict | None = None, note: str = "") -> Submission:
    decision = str(decision or "").strip().lower()
    if decision not in {"confirm", "correct", "reject"}:
        raise validation_error("Decisão inválida.", {"decision": ["Use confirm, correct ou reject."]})
    if corrections is not None and not isinstance(corrections, dict):
        raise validation_error("`corrections` deve ser um objeto.", {"corrections": ["Objeto esperado."]})
    if decision == "correct" and not corrections:
        raise validation_error("`corrections` obrigatório.", {"corrections": ["Informe os campos corrigidos."]})
    with transaction.atomic():
        submission = Submission.objects.select_for_update().select_related("user").filter(pk=submission_id).first()
        if submission is None:
            raise not_found("NOT_FOUND", "Submissão não encontrada.")
        if submission.status in (Submission.STATUS_APPROVED, Submission.STATUS_REJECTED):
            raise conflict("Contribuição já decidida.")
        if submission.user_id == reviewer.id:
            raise DomainError("Não é possível revisar a própria contribuição.", code="FORBIDDEN", status_code=403)
        if decision == "reject":
            return reject_submission(submission_id, reviewer, note or "Submissão rejeitada pela revisão comunitária.")

        corrections = corrections or {}
        touches_allergens = bool(ALLERGEN_FIELDS & set(corrections.keys()))
        requires_staff = submission.status == Submission.STATUS_ESCALATED or touches_allergens
        if requires_staff and not reviewer.is_staff:
            if decision == "confirm":
                raise DomainError(
                    "Esta submissão precisa de aprovação da equipe.",
                    code="LEVEL_REQUIRED",
                    status_code=403,
                )
            if corrections:
                merged = dict(submission.extracted_data or {})
                merged.update(corrections)
                submission.extracted_data = merged
            submission.status = Submission.STATUS_ESCALATED
            submission.save(update_fields=["extracted_data", "status", "updated_at"])
            ReviewAction.objects.create(submission=submission, reviewer=reviewer, decision=decision, corrections=corrections, note=note)
            from notifications.services import notify_user

            notify_user(
                reviewer,
                type="submission_escalated",
                title="Revisão encaminhada à equipe",
                body="Sua revisão foi registrada e a submissão será decidida pela equipe.",
                data={"submission_id": str(submission.id)},
                dedup_key=f"submission_escalated_notification:{submission.id}:{reviewer.id}",
            )
            return submission

        if decision == "confirm":
            submission = _publish_submission_locked(submission, reviewer, overrides=None, decision="confirmed")
        else:
            submission = _publish_submission_locked(submission, reviewer, overrides=corrections, decision="corrected")
        ReviewAction.objects.create(submission=submission, reviewer=reviewer, decision=decision, corrections=corrections, note=note)
        return submission


def create_correction(user, data: dict) -> ProductCorrection:
    if not isinstance(data, dict):
        raise validation_error()
    fields = data.get("fields")
    if not isinstance(fields, dict) or not fields:
        raise validation_error("`fields` obrigatório.", {"fields": ["Objeto de correções obrigatório."]})
    product_id = data.get("product_id")
    try:
        parsed_id = uuid.UUID(str(product_id))
    except (ValueError, TypeError) as exc:
        raise validation_error("`product_id` inválido.", {"product_id": ["UUID esperado."]}) from exc
    product = Product.objects.filter(pk=parsed_id, status=Product.STATUS_PUBLISHED).first()
    if product is None:
        raise not_found("PRODUCT_NOT_FOUND", "Produto não encontrado.")
    note = str(data.get("note") or "")[:2000]
    return ProductCorrection.objects.create(user=user, product=product, fields=fields, note=note)


def serialize_correction(correction: ProductCorrection) -> dict:
    return {
        "id": str(correction.id),
        "product_id": str(correction.product_id),
        "fields": correction.fields,
        "note": correction.note,
        "status": correction.status,
        "created_at": correction.created_at,
        "reviewed_at": correction.reviewed_at,
        "resolution_note": correction.resolution_note,
    }


def serialize_submission(submission: Submission, request=None) -> dict:
    photos = list(submission.photos.all())
    extraction = getattr(submission, "extraction", None) if hasattr(submission, "extraction") else None
    if extraction is None:
        extraction_obj = SubmissionExtraction.objects.filter(submission=submission).first()
        extraction = extraction_obj
    payload = {
        "id": str(submission.id),
        "barcode": submission.barcode,
        "status": submission.status,
        "product_id": str(submission.product_id) if submission.product_id else None,
        "extracted_data": submission.extracted_data,
        "decision": submission.decision,
        "rejection_reason": submission.rejection_reason,
        "reviewed_at": submission.reviewed_at,
        "created_at": submission.created_at,
        "photos": [
            {
                "id": str(photo.id),
                "kind": photo.kind,
                "object_key": photo.object_key,
                "url": media_url(photo.object_key, request),
            }
            for photo in photos
        ],
    }
    if extraction is not None:
        payload["extraction"] = {
            "provider": extraction.provider,
            "model": extraction.model,
            "status": extraction.status,
            "confidence": extraction.confidence,
            "parsed_data": extraction.parsed_data,
            "error": extraction.error,
        }
    return payload


def serialize_submission_admin(submission: Submission, request=None) -> dict:
    payload = serialize_submission(submission, request)
    payload["user"] = {
        "id": str(submission.user_id),
        "name": submission.user.name,
        "email": submission.user.email,
        "handle": submission.user.handle,
    }
    payload["reviews"] = [
        {
            "id": str(review.id),
            "reviewer_id": str(review.reviewer_id) if review.reviewer_id else None,
            "decision": review.decision,
            "corrections": review.corrections,
            "note": review.note,
            "created_at": review.created_at,
        }
        for review in submission.reviews.select_related("reviewer").all()
    ]
    return payload
