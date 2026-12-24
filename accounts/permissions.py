from __future__ import annotations

from rest_framework.exceptions import NotAuthenticated
from rest_framework.permissions import BasePermission

from core.exceptions import DomainError, level_required, premium_required, staff_required, unauthenticated


class IsFirebaseTokenOnly(BasePermission):
    """Valid Firebase Bearer token; a Kume account is not required."""

    def has_permission(self, request, view):
        if getattr(request, "auth", None) is None:
            raise NotAuthenticated()
        return True


class IsRegisteredUser(BasePermission):
    """Valid Firebase token linked to an active Kume account.

    Resolves the local `accounts.User` and injects it as `request.user`.
    """

    def has_permission(self, request, view):
        if getattr(request, "auth", None) is None:
            raise NotAuthenticated()
        from accounts.models import User

        if isinstance(request.user, User) and getattr(request.user, "firebase_uid", None):
            return True
        uid = getattr(request, "firebase_uid", None)
        if not uid:
            raise unauthenticated()
        user = User.objects.select_related("country").filter(firebase_uid=uid).first()
        if user is None:
            raise unauthenticated("Conta Kume não encontrada.")
        if not user.is_active:
            raise DomainError("Conta desativada.", code="ACCOUNT_DISABLED", status_code=403)
        request.user = user
        request.kume_user = user
        return True


class HasEntitlement(BasePermission):
    """Checks `view.required_entitlement` for the registered user."""

    def has_permission(self, request, view):
        code = getattr(view, "required_entitlement", None)
        if not code:
            return True
        from subscriptions.services import has_entitlement

        if not has_entitlement(request.user, code):
            raise premium_required()
        return True


class HasReviewerLevel(BasePermission):
    def has_permission(self, request, view):
        from gamification.services import can_review

        if not can_review(request.user):
            raise level_required("Nível Revisor necessário para esta ação.")
        return True


class HasCollaboratorLevel(BasePermission):
    def has_permission(self, request, view):
        from gamification.services import can_suggest_correction

        if not can_suggest_correction(request.user):
            raise level_required("Nível Colaborador necessário para sugerir correções.")
        return True


class IsStaff(BasePermission):
    def has_permission(self, request, view):
        if not getattr(request.user, "is_staff", False):
            raise staff_required()
        return True
