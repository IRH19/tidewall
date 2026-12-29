"""Checks Keycloak access tokens. Keys are cached, so requests do not wait for Keycloak."""

import os
from dataclasses import dataclass
from functools import cache
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Caller:
    client_id: str
    roles: frozenset[str]
    expires_at: int


@cache
def keys() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(os.environ["OIDC_JWKS_URL"], timeout=3)


def authenticate(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Caller:
    unauthorized = HTTPException(401, "Sign in again.", {"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise unauthorized
    try:
        claims = jwt.decode(
            credentials.credentials,
            keys().get_signing_key_from_jwt(credentials.credentials).key,
            algorithms=["RS256"],
            audience="api",
            issuer=os.environ["OIDC_ISSUER"],
            options={"require": ["exp", "iss", "aud", "azp"]},
            leeway=5,
        )
    except jwt.PyJWKClientConnectionError as error:
        raise HTTPException(503, "The sign-in service cannot be reached.") from error
    except jwt.PyJWTError as error:
        raise unauthorized from error
    roles = frozenset(claims.get("realm_access", {}).get("roles", []))
    return Caller(claims["azp"], roles, claims["exp"])


def require(role: str):
    def check(caller: Annotated[Caller, Depends(authenticate)]) -> Caller:
        if role not in caller.roles:
            raise HTTPException(403, "Your account does not have access to this.")
        return caller

    return check
