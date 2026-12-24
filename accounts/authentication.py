from __future__ import annotations

from dataclasses import dataclass

from rest_framework.authentication import BaseAuthentication, get_authorization_header

from core.exceptions import service_unavailable, unauthenticated
from integrations.firebase.auth import (
    FirebaseTokenError,
    FirebaseUnavailable,
    verify_id_token,
)


@dataclass
class FirebasePrincipal:
    uid: str
    claims: dict

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def is_anonymous(self) -> bool:
        return False

    def get_username(self) -> str:
        return self.uid


class FirebaseTokenAuthentication(BaseAuthentication):
    keyword = "Bearer"

    def authenticate_header(self, request):
        return self.keyword

    def authenticate(self, request):
        header = get_authorization_header(request)
        if not header:
            return None
        parts = header.decode("utf-8", errors="ignore").split()
        if len(parts) != 2 or parts[0].lower() != self.keyword.lower():
            raise unauthenticated("Cabeçalho Authorization inválido.")
        token = parts[1]
        try:
            claims = verify_id_token(token)
        except FirebaseTokenError as exc:
            raise unauthenticated("Token inválido, expirado ou revogado.") from exc
        except FirebaseUnavailable as exc:
            raise service_unavailable("Não foi possível validar o token no Firebase.") from exc

        uid = str(claims.get("uid") or claims.get("sub") or claims.get("user_id") or "")
        if not uid:
            raise unauthenticated("Token sem identificador de usuário.")
        principal = FirebasePrincipal(uid=uid, claims=claims)
        request.firebase_uid = uid
        request.firebase_claims = claims
        return (principal, principal)
