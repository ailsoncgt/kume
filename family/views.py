from __future__ import annotations

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasEntitlement, IsRegisteredUser
from catalog.services import get_product_or_404
from core.exceptions import not_found
from family import services
from family.models import FamilyMember
from scoring.services import evaluate_product, get_user_language


class FamilyEntitlementMixin:
    permission_classes = [IsRegisteredUser, HasEntitlement]
    required_entitlement = "family"


class FamilyListCreateView(FamilyEntitlementMixin, APIView):
    def get(self, request, *args, **kwargs):
        members = FamilyMember.objects.filter(owner=request.user)
        return Response(
            {
                "members": [services.serialize_member(member) for member in members],
                "seats": services.family_seats_for(request.user),
            },
            status=status.HTTP_200_OK,
        )

    def post(self, request, *args, **kwargs):
        member = services.add_member(request.user, request.data)
        return Response(services.serialize_member(member), status=status.HTTP_201_CREATED)


class FamilyDetailView(FamilyEntitlementMixin, APIView):
    def _get_member(self, request, member_id):
        member = FamilyMember.objects.filter(owner=request.user, pk=member_id).first()
        if member is None:
            raise not_found("NOT_FOUND", "Perfil de família não encontrado.")
        return member

    def patch(self, request, member_id, *args, **kwargs):
        member = self._get_member(request, member_id)
        member = services.update_member(member, request.data)
        return Response(services.serialize_member(member), status=status.HTTP_200_OK)

    def delete(self, request, member_id, *args, **kwargs):
        member = self._get_member(request, member_id)
        member.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProductFamilyView(FamilyEntitlementMixin, APIView):
    def get(self, request, product_id, *args, **kwargs):
        product = get_product_or_404(product_id)
        members = list(FamilyMember.objects.filter(owner=request.user))
        language = get_user_language(request.user)
        results = []
        for member in members:
            evaluation = evaluate_product(product, services.member_profile(member), language=language)
            results.append(
                {
                    "member": services.serialize_member(member),
                    "for_you": evaluation["for_you"],
                    "safety": evaluation["safety"],
                }
            )
        return Response({"product_id": str(product.id), "members": results}, status=status.HTTP_200_OK)
