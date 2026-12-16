"""Visitors sign in with Supabase Auth in the browser and send its access token as
`Authorization: Bearer <token>`. The API checks the token's signature and claims itself,
without calling Supabase on every request."""

import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, Request, status

from .config import Settings, get_settings


@dataclass(frozen=True)
class User:
    id: uuid.UUID
    email: str | None
    name: str
    avatar: str | None
    is_admin: bool


@lru_cache
def _jwks_client(supabase_url: str) -> jwt.PyJWKClient:
    # Supabase publishes the project's public signing keys here; they are cached
    return jwt.PyJWKClient(f"{supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json", cache_keys=True)


def decode_token(token: str, settings: Settings) -> dict[str, Any]:
    options = {"require": ["exp", "sub", "aud"]}
    header = jwt.get_unverified_header(token)
    if header.get("alg") == "HS256":
        if not settings.supabase_jwt_secret:
            raise jwt.InvalidTokenError("HS256 tokens are not accepted")
        return jwt.decode(
            token,
            settings.supabase_jwt_secret,
            algorithms=["HS256"],
            audience="authenticated",
            options=options,
        )
    if not settings.supabase_url:
        raise jwt.InvalidTokenError("Sign-in is not configured")
    key = _jwks_client(settings.supabase_url).get_signing_key_from_jwt(token)
    return jwt.decode(
        token,
        key,
        algorithms=["ES256", "RS256"],
        audience="authenticated",
        issuer=f"{settings.supabase_url.rstrip('/')}/auth/v1",
        options=options,
    )


def user_from_claims(claims: dict[str, Any], settings: Settings) -> User:
    meta = claims.get("user_metadata") or {}
    email = claims.get("email") or None
    name = meta.get("full_name") or meta.get("name") or meta.get("user_name") or (email or "").split("@")[0]
    admins = {e.lower() for e in settings.admin_emails}
    return User(
        id=uuid.UUID(claims["sub"]),
        email=email,
        name=(name or "Visitor")[:100],
        avatar=meta.get("avatar_url") or meta.get("picture"),
        is_admin=bool(email) and email.lower() in admins and bool(claims.get("email_verified", True)),
    )


def optional_user(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> User | None:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    try:
        claims = decode_token(header[7:].strip(), settings)
    except (jwt.PyJWTError, ValueError, KeyError) as error:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Your session has expired. Please sign in again."
        ) from error
    if claims.get("role") != "authenticated":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in.")
    return user_from_claims(claims, settings)


def current_user(user: Annotated[User | None, Depends(optional_user)]) -> User:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in.")
    return user


def admin_user(user: Annotated[User, Depends(current_user)]) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the site owner can do that.")
    return user


OptionalUser = Annotated[User | None, Depends(optional_user)]
CurrentUser = Annotated[User, Depends(current_user)]
AdminUser = Annotated[User, Depends(admin_user)]
