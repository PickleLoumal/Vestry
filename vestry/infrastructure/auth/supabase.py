"""Supabase Auth JWT verification."""

from __future__ import annotations

import inspect
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

MAX_SUPABASE_JWT_LENGTH = 8192

# PyJWT >= 2.10 rejects tokens whose ``iat`` is even one second in the future.
# A freshly issued Supabase token used immediately (the desktop app and the
# release smoke test both do this) then 401s whenever the verifying host's
# clock trails Supabase's by any amount. 30s is the conventional allowance
# and also applies to ``exp``/``nbf``.
CLOCK_SKEW_LEEWAY_SECONDS = 30


class SupabaseJwtError(ValueError):
    """Raised when a Supabase access token cannot be trusted."""


class SupabaseSigningKeysUnavailable(SupabaseJwtError):
    """The verifier could not obtain usable signing keys from its configured issuer."""


@dataclass(frozen=True, slots=True)
class SupabaseJwtClaims:
    subject: str
    role: str | None
    email: str | None
    issuer: str
    audience: str
    payload: dict[str, Any]


class SupabaseJwtVerifier:
    """Verify Supabase Auth access tokens against the project JWKS endpoint."""

    def __init__(
        self,
        *,
        supabase_url: str,
        audience: str = "authenticated",
        issuer: str | None = None,
        jwks_url: str | None = None,
        jwks_fetcher: Callable[[], Any] | None = None,
        cache_ttl_seconds: int = 300,
    ) -> None:
        self._supabase_url = supabase_url.rstrip("/")
        self._audience = audience
        self._issuer = issuer or f"{self._supabase_url}/auth/v1"
        self._jwks_url = jwks_url or f"{self._issuer}/.well-known/jwks.json"
        self._jwks_fetcher = jwks_fetcher
        self._cache_ttl_seconds = cache_ttl_seconds
        self._cached_jwks: dict[str, Any] | None = None
        self._cached_at = 0.0

    async def verify(self, token: str) -> SupabaseJwtClaims:
        if len(token) > MAX_SUPABASE_JWT_LENGTH:
            raise SupabaseJwtError("Supabase JWT is too large")

        header = self._unverified_header(token)
        kid = header.get("kid")
        alg = header.get("alg")
        if not isinstance(kid, str) or not kid:
            raise SupabaseJwtError("Supabase JWT is missing a signing key id")
        if alg not in {"ES256", "RS256"}:
            raise SupabaseJwtError("Unsupported Supabase JWT signing algorithm")

        jwk = await self._find_jwk(kid)
        try:
            key = jwt.PyJWK(jwk).key
        except (jwt.InvalidKeyError, jwt.PyJWKError, ValueError, TypeError) as exc:
            self._cached_jwks = None
            raise SupabaseSigningKeysUnavailable(
                "Supabase JWT signing key is malformed"
            ) from exc
        try:
            payload = jwt.decode(
                token,
                key=key,
                algorithms=[alg],
                audience=self._audience,
                issuer=self._issuer,
                leeway=CLOCK_SKEW_LEEWAY_SECONDS,
            )
        except jwt.InvalidAudienceError as exc:
            raise SupabaseJwtError("Invalid audience") from exc
        except jwt.InvalidIssuerError as exc:
            raise SupabaseJwtError("Invalid issuer") from exc
        except jwt.ExpiredSignatureError as exc:
            raise SupabaseJwtError("Supabase JWT has expired") from exc
        except jwt.ImmatureSignatureError as exc:
            raise SupabaseJwtError(
                "Supabase JWT is not yet valid (clock skew)"
            ) from exc
        except jwt.InvalidTokenError as exc:
            raise SupabaseJwtError(
                f"Invalid Supabase JWT ({type(exc).__name__})"
            ) from exc

        subject = payload.get("sub")
        if not isinstance(subject, str) or not subject:
            raise SupabaseJwtError("Supabase JWT is missing subject")

        audience = payload.get("aud")
        if isinstance(audience, list):
            audience_value = ",".join(str(item) for item in audience)
        else:
            audience_value = str(audience)

        role = payload.get("role")
        email = payload.get("email")
        return SupabaseJwtClaims(
            subject=subject,
            role=role if isinstance(role, str) else None,
            email=email if isinstance(email, str) else None,
            issuer=str(payload.get("iss")),
            audience=audience_value,
            payload=dict(payload),
        )

    @staticmethod
    def _unverified_header(token: str) -> dict[str, Any]:
        try:
            return jwt.get_unverified_header(token)
        except jwt.InvalidTokenError as exc:
            raise SupabaseJwtError("Invalid Supabase JWT header") from exc

    async def _find_jwk(self, kid: str) -> dict[str, Any]:
        cached_before_lookup = self._has_fresh_cached_jwks()
        jwks = await self._get_jwks()
        jwk = self._jwk_for_kid(jwks, kid)
        if jwk is not None:
            return jwk

        if cached_before_lookup:
            refreshed_jwks = await self._get_jwks(force_refresh=True)
            jwk = self._jwk_for_kid(refreshed_jwks, kid)
            if jwk is not None:
                return jwk

        raise SupabaseJwtError("Unknown Supabase JWT signing key")

    @staticmethod
    def _jwk_for_kid(jwks: dict[str, Any], kid: str) -> dict[str, Any] | None:
        for key in jwks["keys"]:
            if isinstance(key, dict) and key.get("kid") == kid:
                return key
        return None

    def _has_fresh_cached_jwks(self) -> bool:
        return (
            self._cached_jwks is not None
            and time.monotonic() - self._cached_at < self._cache_ttl_seconds
        )

    async def _get_jwks(self, *, force_refresh: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if not force_refresh and self._has_fresh_cached_jwks():
            return self._cached_jwks

        if self._jwks_fetcher is not None:
            raw = self._jwks_fetcher()
            jwks = await raw if inspect.isawaitable(raw) else raw
        else:
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    response = await client.get(self._jwks_url)
                    response.raise_for_status()
                    jwks = response.json()
            except httpx.HTTPError as exc:
                raise SupabaseSigningKeysUnavailable(
                    "Supabase JWKS fetch failed"
                ) from exc
            except ValueError as exc:
                raise SupabaseSigningKeysUnavailable(
                    "Supabase JWKS response is malformed"
                ) from exc

        if not isinstance(jwks, dict) or not isinstance(jwks.get("keys"), list):
            raise SupabaseSigningKeysUnavailable("Supabase JWKS response is malformed")
        self._cached_jwks = jwks
        self._cached_at = now
        return jwks
