from __future__ import annotations

import time
from uuid import uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException

from vestry.infrastructure.auth import supabase as supabase_auth
from vestry.infrastructure.auth.supabase import (
    MAX_SUPABASE_JWT_LENGTH,
    SupabaseJwtError,
    SupabaseJwtVerifier,
    SupabaseSigningKeysUnavailable,
)

_REAL_ASYNC_CLIENT = httpx.AsyncClient


def _ec_private_key():
    return ec.generate_private_key(ec.SECP256R1())


def _public_jwk(private_key, *, kid: str) -> dict[str, object]:
    jwk = jwt.algorithms.ECAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    jwk.update({"kid": kid, "alg": "ES256", "use": "sig"})
    return jwk


def _access_token(
    private_key,
    *,
    kid: str,
    subject: str,
    issuer: str,
    audience: str = "authenticated",
    expires_at: int | None = None,
    issued_at: int | None = None,
) -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "sub": subject,
            "iss": issuer,
            "aud": audience,
            "role": "authenticated",
            "email": "j@example.test",
            "exp": expires_at if expires_at is not None else now + 300,
            "iat": issued_at if issued_at is not None else now - 5,
        },
        private_key,
        algorithm="ES256",
        headers={"kid": kid, "typ": "JWT"},
    )


@pytest.mark.asyncio
async def test_supabase_jwt_verifier_accepts_valid_es256_access_token() -> None:
    issuer = "https://project-ref.supabase.co/auth/v1"
    key = _ec_private_key()
    user_id = str(uuid4())
    token = _access_token(key, kid="kid-1", subject=user_id, issuer=issuer)

    verifier = SupabaseJwtVerifier(
        supabase_url="https://project-ref.supabase.co",
        jwks_fetcher=lambda: {"keys": [_public_jwk(key, kid="kid-1")]},
    )

    claims = await verifier.verify(token)

    assert claims.subject == user_id
    assert claims.role == "authenticated"
    assert claims.email == "j@example.test"


@pytest.mark.asyncio
async def test_supabase_jwt_verifier_rejects_oversized_token_before_parsing(
    monkeypatch,
) -> None:
    verifier = SupabaseJwtVerifier(
        supabase_url="https://project-ref.supabase.co",
        jwks_fetcher=lambda: pytest.fail("JWKS should not be fetched"),
    )

    monkeypatch.setattr(
        supabase_auth.jwt,
        "get_unverified_header",
        lambda _token: pytest.fail("JWT header should not be parsed"),
    )

    with pytest.raises(SupabaseJwtError, match="Supabase JWT is too large"):
        await verifier.verify("x" * (MAX_SUPABASE_JWT_LENGTH + 1))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("audience", "kid", "issuer_override", "expires_at", "expected"),
    [
        ("wrong-audience", "kid-1", None, None, "Invalid audience"),
        (
            "authenticated",
            "unknown-kid",
            None,
            None,
            "Unknown Supabase JWT signing key",
        ),
        (
            "authenticated",
            "kid-1",
            "https://evil.example/auth/v1",
            None,
            "Invalid issuer",
        ),
        (
            "authenticated",
            "kid-1",
            None,
            # Must exceed the clock-skew leeway to count as expired.
            int(time.time()) - 120,
            "Supabase JWT has expired",
        ),
    ],
)
async def test_supabase_jwt_verifier_rejects_invalid_access_tokens(
    audience: str,
    kid: str,
    issuer_override: str | None,
    expires_at: int | None,
    expected: str,
) -> None:
    issuer = "https://project-ref.supabase.co/auth/v1"
    key = _ec_private_key()
    token = _access_token(
        key,
        kid=kid,
        subject=str(uuid4()),
        issuer=issuer_override or issuer,
        audience=audience,
        expires_at=expires_at,
    )
    verifier = SupabaseJwtVerifier(
        supabase_url="https://project-ref.supabase.co",
        jwks_fetcher=lambda: {"keys": [_public_jwk(key, kid="kid-1")]},
    )

    with pytest.raises(SupabaseJwtError, match=expected):
        await verifier.verify(token)


@pytest.mark.asyncio
async def test_supabase_jwt_verifier_tolerates_small_clock_skew_on_iat() -> None:
    """Regression: release smoke 401ed when the CI runner clock trailed Supabase.

    PyJWT >= 2.10 validates ``iat``; a freshly issued token used immediately
    has ``iat`` "in the future" on a host whose clock runs a few seconds slow.
    """

    issuer = "https://project-ref.supabase.co/auth/v1"
    key = _ec_private_key()
    user_id = str(uuid4())
    token = _access_token(
        key,
        kid="kid-1",
        subject=user_id,
        issuer=issuer,
        issued_at=int(time.time()) + 10,
    )
    verifier = SupabaseJwtVerifier(
        supabase_url="https://project-ref.supabase.co",
        jwks_fetcher=lambda: {"keys": [_public_jwk(key, kid="kid-1")]},
    )

    claims = await verifier.verify(token)

    assert claims.subject == user_id


@pytest.mark.asyncio
async def test_supabase_jwt_verifier_rejects_iat_beyond_leeway() -> None:
    issuer = "https://project-ref.supabase.co/auth/v1"
    key = _ec_private_key()
    token = _access_token(
        key,
        kid="kid-1",
        subject=str(uuid4()),
        issuer=issuer,
        issued_at=int(time.time()) + 120,
    )
    verifier = SupabaseJwtVerifier(
        supabase_url="https://project-ref.supabase.co",
        jwks_fetcher=lambda: {"keys": [_public_jwk(key, kid="kid-1")]},
    )

    with pytest.raises(SupabaseJwtError, match="not yet valid"):
        await verifier.verify(token)


@pytest.mark.asyncio
async def test_supabase_jwt_verifier_refreshes_cached_jwks_for_rotated_key() -> None:
    issuer = "https://project-ref.supabase.co/auth/v1"
    old_key = _ec_private_key()
    rotated_key = _ec_private_key()
    user_id = str(uuid4())
    old_token = _access_token(
        old_key,
        kid="old-kid",
        subject=user_id,
        issuer=issuer,
    )
    rotated_token = _access_token(
        rotated_key,
        kid="rotated-kid",
        subject=user_id,
        issuer=issuer,
    )
    jwks_responses = [
        {"keys": [_public_jwk(old_key, kid="old-kid")]},
        {
            "keys": [
                _public_jwk(old_key, kid="old-kid"),
                _public_jwk(rotated_key, kid="rotated-kid"),
            ]
        },
    ]

    def fetch_jwks() -> dict[str, object]:
        return jwks_responses.pop(0)

    verifier = SupabaseJwtVerifier(
        supabase_url="https://project-ref.supabase.co",
        jwks_fetcher=fetch_jwks,
    )

    await verifier.verify(old_token)
    claims = await verifier.verify(rotated_token)

    assert claims.subject == user_id
    assert jwks_responses == []


@pytest.mark.asyncio
async def test_supabase_jwt_verifier_rejects_malformed_signing_key() -> None:
    issuer = "https://project-ref.supabase.co/auth/v1"
    key = _ec_private_key()
    token = _access_token(
        key,
        kid="kid-1",
        subject=str(uuid4()),
        issuer=issuer,
    )
    verifier = SupabaseJwtVerifier(
        supabase_url="https://project-ref.supabase.co",
        jwks_fetcher=lambda: {"keys": [{"kid": "kid-1", "kty": "EC"}]},
    )

    with pytest.raises(
        SupabaseSigningKeysUnavailable,
        match="Supabase JWT signing key is malformed",
    ):
        await verifier.verify(token)


@pytest.mark.asyncio
async def test_supabase_jwt_verifier_wraps_jwks_fetch_failures(monkeypatch) -> None:
    issuer = "https://project-ref.supabase.co/auth/v1"
    key = _ec_private_key()
    token = _access_token(
        key,
        kid="kid-1",
        subject=str(uuid4()),
        issuer=issuer,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network unavailable", request=request)

    monkeypatch.setattr(
        supabase_auth.httpx,
        "AsyncClient",
        lambda **_kwargs: _REAL_ASYNC_CLIENT(
            transport=httpx.MockTransport(handler),
        ),
    )
    verifier = SupabaseJwtVerifier(supabase_url="https://project-ref.supabase.co")

    with pytest.raises(
        SupabaseSigningKeysUnavailable, match="Supabase JWKS fetch failed"
    ):
        await verifier.verify(token)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid",
    [
        None,
        {},
        {"keys": [{"kid": "kid-1", "kty": "EC"}]},
        {"keys": [{"kid": "kid-1", "kty": "RSA", "e": "QQ", "n": []}]},
    ],
)
async def test_identity_returns_503_for_unusable_signing_keys_then_verifies_again(
    monkeypatch, invalid
):
    from vestry.presentation.dependencies import auth

    issuer = "https://project-ref.supabase.co/auth/v1"
    key = _ec_private_key()
    user_id = str(uuid4())
    token = _access_token(key, kid="kid-1", subject=user_id, issuer=issuer)
    responses = iter([invalid, {"keys": [_public_jwk(key, kid="kid-1")]}])
    verifier = SupabaseJwtVerifier(
        supabase_url="https://project-ref.supabase.co",
        jwks_fetcher=lambda: next(responses),
    )
    monkeypatch.setattr(auth, "_get_supabase_verifier", lambda: verifier)
    monkeypatch.setattr(auth, "_supabase_auth_enabled", lambda: True)
    with pytest.raises(HTTPException) as failed:
        await auth.get_supabase_identity(f"Bearer {token}")
    assert failed.value.status_code == 503
    assert isinstance(failed.value.__cause__, SupabaseSigningKeysUnavailable)
    assert (await auth.get_supabase_identity(f"Bearer {token}")).actor == user_id
    expired = _access_token(
        key,
        kid="kid-1",
        subject=user_id,
        issuer=issuer,
        expires_at=int(time.time()) - 300,
    )
    with pytest.raises(HTTPException) as rejected:
        await auth.get_supabase_identity(f"Bearer {expired}")
    assert rejected.value.status_code == 401
