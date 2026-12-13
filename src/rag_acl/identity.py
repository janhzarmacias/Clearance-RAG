"""Identidad: de un token firmado a un `Principal`.

Hay dos emisores y **una sola** ruta de autorización: los roles salen siempre de los grupos del token.

- `oidc`: un proveedor real (Keycloak en este repo; en producción, p. ej., Entra ID). Firma RS256 y JWKS.
- `demo`: un emisor local sin contraseñas para probar rápido. Solo para localhost.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Protocol

import jwt

from .config import Settings
from .models import Principal, User

log = logging.getLogger(__name__)

DEMO_ISSUER = "rag-acl-demo"
TTL_SECONDS = 3600
_REQUIRED = ["sub", "aud", "exp", "iat", "iss"]


def principal_from_claims(claims: dict, group_roles: dict[str, str]) -> Principal:
    """Solo los grupos declarados en la política dan acceso; cualquier otro se ignora."""
    groups = claims.get("groups")
    groups = groups if isinstance(groups, list) else []
    roles = {group_roles[g] for g in groups if isinstance(g, str) and g in group_roles}
    return Principal(
        subject=str(claims["sub"]),
        roles=tuple(sorted(roles)),
        username=str(claims.get("preferred_username", "")),
        name=str(claims.get("name", "")),
        issued_at=int(claims["iat"]),
    )


class TokenVerifier(Protocol):
    def verify(self, token: str) -> Principal | None: ...


class DemoIssuer:
    def __init__(self, secret: str, audience: str, group_roles: dict[str, str]) -> None:
        self.secret = secret
        self.audience = audience
        self.group_roles = group_roles

    def issue(self, user: User, ttl: int = TTL_SECONDS) -> str:
        role_groups = {role: group for group, role in self.group_roles.items()}
        now = int(time.time())
        claims = {
            "iss": DEMO_ISSUER,
            "aud": self.audience,
            "sub": user.id,
            "preferred_username": user.id,
            "name": user.name,
            "groups": [role_groups[r] for r in user.roles],
            "iat": now,
            "exp": now + ttl,
        }
        return jwt.encode(claims, self.secret, algorithm="HS256")

    def verify(self, token: str) -> Principal | None:
        try:
            claims = jwt.decode(
                token, self.secret, algorithms=["HS256"], audience=self.audience, issuer=DEMO_ISSUER,
                options={"require": _REQUIRED},
            )
        except jwt.InvalidTokenError:
            return None
        return principal_from_claims(claims, self.group_roles)


class OidcVerifier:
    def __init__(self, issuer: str, jwks_url: str, audience: str, group_roles: dict[str, str]) -> None:
        self.issuer = issuer
        self.audience = audience
        self.group_roles = group_roles
        self.keys = jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=300, timeout=5)

    def verify(self, token: str) -> Principal | None:
        try:
            key = self.keys.get_signing_key_from_jwt(token).key
            # El algoritmo se fija aquí: nunca se toma del encabezado del token.
            claims = jwt.decode(
                token, key, algorithms=["RS256"], audience=self.audience, issuer=self.issuer,
                options={"require": _REQUIRED}, leeway=5,
            )
        except jwt.PyJWKClientConnectionError:
            log.error("no se pudo obtener el JWKS del proveedor de identidad")
            return None
        except jwt.PyJWTError:
            return None
        return principal_from_claims(claims, self.group_roles)


class DelegationVerifier:
    """Token delegado (RFC 8693): la persona en `sub`, el agente en `act`. Los roles salen de `groups`."""

    def __init__(self, issuer: str, public_key: str, audience: str, group_roles: dict[str, str]) -> None:
        self.issuer = issuer
        self.public_key = public_key
        self.audience = audience
        self.group_roles = group_roles

    def verify(self, token: str) -> Principal | None:
        try:
            claims = jwt.decode(
                token, self.public_key, algorithms=["RS256"], audience=self.audience, issuer=self.issuer,
                options={"require": _REQUIRED},
            )
        except jwt.InvalidTokenError:
            return None
        # Sin actor no es una delegación: este emisor no puede presentarse como la persona directamente.
        if not isinstance(claims.get("act"), dict) or not claims["act"].get("sub"):
            return None
        return principal_from_claims(claims, self.group_roles)


class AnyVerifier:
    def __init__(self, *verifiers: TokenVerifier) -> None:
        self.verifiers = verifiers

    def verify(self, token: str) -> Principal | None:
        return next((p for v in self.verifiers if (p := v.verify(token))), None)


def with_delegation(primary: TokenVerifier, settings: Settings, audience: str,
                    group_roles: dict[str, str]) -> TokenVerifier:
    if not settings.delegation_issuer:
        return primary
    if not settings.delegation_public_key_file:
        raise RuntimeError("DELEGATION_ISSUER requiere DELEGATION_PUBLIC_KEY_FILE")
    public_key = Path(settings.delegation_public_key_file).read_text(encoding="utf-8")
    return AnyVerifier(primary, DelegationVerifier(settings.delegation_issuer, public_key, audience, group_roles))


def build_verifier(settings: Settings, audience: str, group_roles: dict[str, str]) -> TokenVerifier:
    if settings.auth_mode == "demo":
        return DemoIssuer(settings.jwt_secret, audience, group_roles)
    if settings.auth_mode == "oidc":
        required = (("OIDC_ISSUER", settings.oidc_issuer), ("OIDC_JWKS_URL", settings.oidc_jwks_url))
        missing = [name for name, value in required if not value]
        if missing:
            raise RuntimeError(f"AUTH_MODE=oidc requiere: {', '.join(missing)}")
        return OidcVerifier(settings.oidc_issuer, settings.oidc_jwks_url, audience, group_roles)
    raise RuntimeError(f"AUTH_MODE desconocido: {settings.auth_mode!r} (usa demo u oidc)")
