from __future__ import annotations

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import (
    HasCollaboratorLevel,
    HasReviewerLevel,
    IsRegisteredUser,
)
from contributions import services
from contributions.models import Submission
from core.exceptions import DomainError, validation_error
from core.pagination import StandardPagination


class RequestCreateView(APIView):
    permission_classes = [IsRegisteredUser]

    def post(self, request, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        payload, response_status, _ = services.create_or_get_request(request.user, body.get("barcode"))
        return Response(payload, status=response_status)


class RequestSubscribeView(APIView):
    permission_classes = [IsRegisteredUser]

    def post(self, request, ean, *args, **kwargs):
        payload, response_status = services.subscribe_to_request(request.user, ean)
        return Response(payload, status=response_status)

    def delete(self, request, ean, *args, **kwargs):
        services.unsubscribe_from_request(request.user, ean)
        return Response(status=status.HTTP_204_NO_CONTENT)


class UploadUrlView(APIView):
    permission_classes = [IsRegisteredUser]

    def post(self, request, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        tickets = services.create_upload_tickets(
            request.user,
            body.get("barcode"),
            body.get("photos"),
            request=request,
        )
        return Response({"tickets": tickets}, status=status.HTTP_201_CREATED)


@csrf_exempt
def local_upload_view(request, ticket_id):
    if request.method != "PUT":
        return JsonResponse({"code": "METHOD_NOT_ALLOWED", "detail": "Método não permitido."}, status=405)
    try:
        services.receive_local_upload(ticket_id, request)
    except DomainError as exc:
        body = {"code": exc.code, "detail": str(exc.detail)}
        body.update(exc.extras)
        return JsonResponse(body, status=exc.status_code)
    return JsonResponse({"uploaded": True}, status=200)


class SubmissionView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        queryset = Submission.objects.filter(user=request.user).prefetch_related("photos")
        wanted_status = str(request.query_params.get("status") or "").strip()
        if wanted_status:
            allowed = {choice for choice, _ in Submission.STATUS_CHOICES}
            if wanted_status not in allowed:
                raise validation_error("Status inválido.", {"status": [f"Use um destes: {', '.join(sorted(allowed))}."]})
            queryset = queryset.filter(status=wanted_status)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        items = [services.serialize_submission(submission, request) for submission in page]
        return paginator.get_paginated_response(items)

    def post(self, request, *args, **kwargs):
        submission = services.create_submission(request.user, request.data)
        return Response(services.serialize_submission(submission, request), status=status.HTTP_201_CREATED)


class CorrectionsView(APIView):
    permission_classes = [IsRegisteredUser, HasCollaboratorLevel]

    def post(self, request, *args, **kwargs):
        correction = services.create_correction(request.user, request.data)
        return Response(services.serialize_correction(correction), status=status.HTTP_201_CREATED)


class ReviewQueueView(APIView):
    permission_classes = [IsRegisteredUser, HasReviewerLevel]

    def get(self, request, *args, **kwargs):
        queryset = (
            Submission.objects.filter(status=Submission.STATUS_IN_REVIEW)
            .exclude(user=request.user)
            .select_related("user")
            .prefetch_related("photos", "extraction")
            .order_by("created_at")
        )
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        items = [services.serialize_submission(submission, request) for submission in page]
        return paginator.get_paginated_response(items)


class ReviewDecisionView(APIView):
    permission_classes = [IsRegisteredUser, HasReviewerLevel]

    def post(self, request, submission_id, *args, **kwargs):
        body = request.data if isinstance(request.data, dict) else {}
        submission = services.review_submission(
            request.user,
            submission_id,
            body.get("decision"),
            corrections=body.get("corrections"),
            note=str(body.get("note") or ""),
        )
        return Response(services.serialize_submission(submission, request), status=status.HTTP_200_OK)
