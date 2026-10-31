"""Actor-owned Sign in with ChatGPT sessions for the public Responses API.

Protocol references and upstream revisions are recorded in
docs/architecture/openai-chatgpt.md. Tokens never leave the backend. The existing
encrypted credential store owns persistence; a PostgreSQL session advisory lock
serializes rotating refresh tokens across workers, including across commits.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import math
import re
import secrets
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from vestry.config import settings
from vestry.ledger.db import independent_session_scope, initialize_ledger_engine
from vestry.ledger.models import ProviderCredentialModel
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.runtime.provider_credentials import (
    SecureCredentialStorageError,
    decrypt_secret,
    encrypt_secret,
    require_chatgpt_secure_storage,
    resolve_provider_api_key,
)

ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
SHARING_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {SHARING_SCOPE}"
_CLIENT_ID = re.compile(r"[A-Za-z0-9_-]{1,200}\Z")
_locked_connection: ContextVar[AsyncConnection | None] = ContextVar(
    "chatgpt_connection", default=None
)


class ChatGPTAuthError(RuntimeError):
    def __init__(self, code: str, *, retryable: bool = False) -> None:
        # Never retain provider bodies or token-bearing request/exception objects.
        super().__init__(f"ChatGPT connection: {code}")
        self.code = code
        self.retryable = retryable


def _require_secure_storage() -> None:
    try:
        require_chatgpt_secure_storage()
    except SecureCredentialStorageError as exc:
        raise ChatGPTAuthError(str(exc)) from None


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    access_token: str = Field(repr=False, min_length=1)
    refresh_token: str | None = Field(default=None, repr=False)
    expires_at: float
    earliest_refresh_at: float | None = None


class PendingTokens(BaseModel):
    credentials: Credentials | None = Field(default=None, repr=False)
    scopes: list[str]
    id_token: str | None = Field(default=None, repr=False)
    received_at: float
    nonce: str | None = Field(default=None, repr=False)


class ChatGPTProfile(BaseModel):
    id: str
    client_id: str
    subject: str | None = None
    email: str | None = None
    name: str | None = None
    status: Literal["connected", "disconnected", "reauth_required", "pending"] = (
        "pending"
    )
    scopes: list[str] = Field(default_factory=list)
    credentials: Credentials | None = Field(default=None, repr=False)
    id_token: str | None = Field(default=None, repr=False)
    pending: PendingTokens | None = Field(default=None, repr=False)

    @property
    def sharing(self) -> bool:
        return (
            self.status == "connected"
            and self.credentials is not None
            and SHARING_SCOPE in self.scopes
        )


class ChatGPTState(BaseModel):
    version: Literal[1] = 1
    owner_user_id: str
    host_id: str = Field(default_factory=lambda: f"urn:uuid:{uuid.uuid4()}")
    active_profile_id: str | None = None
    profiles: list[ChatGPTProfile] = Field(default_factory=list, max_length=32)

    def profile(self, profile_id: str | None = None) -> ChatGPTProfile:
        selected = profile_id or self.active_profile_id
        for profile in self.profiles:
            if profile.id == selected:
                return profile
        raise ChatGPTAuthError("account_not_connected")


@asynccontextmanager
async def _account_lock(owner: str) -> AsyncIterator[None]:
    engine = await initialize_ledger_engine()
    key = int.from_bytes(
        hashlib.sha256(f"chatgpt:{owner}".encode()).digest()[:8], "big", signed=True
    )
    async with engine.connect() as connection:
        try:
            async with asyncio.timeout(45):
                await connection.execute(
                    text("SELECT pg_advisory_lock(:key)"), {"key": key}
                )
            await connection.commit()
            context = _locked_connection.set(connection)
            try:
                yield
            finally:
                _locked_connection.reset(context)
        finally:
            # Closing/invalidation also releases the lock if cancellation or a
            # broken connection prevents the explicit unlock.
            try:
                await connection.execute(
                    text("SELECT pg_advisory_unlock(:key)"), {"key": key}
                )
                await connection.commit()
            except BaseException:
                await connection.invalidate()
                raise


async def _read(owner: str) -> ChatGPTState:
    with ledger_owner_scope(owner):
        async with independent_session_scope(
            connection=_locked_connection.get()
        ) as session:
            payload = await session.scalar(
                select(ProviderCredentialModel.encrypted_secret).where(
                    ProviderCredentialModel.owner_user_id == owner,
                    ProviderCredentialModel.provider == "chatgpt",
                )
            )
    if payload is None:
        return ChatGPTState(owner_user_id=owner)
    try:
        state = ChatGPTState.model_validate_json(
            decrypt_secret(owner_user_id=owner, provider="chatgpt", payload=payload)
        )
    except SecureCredentialStorageError as exc:
        raise ChatGPTAuthError(str(exc)) from None
    except ValueError:
        raise ChatGPTAuthError("stored_credentials_invalid") from None
    if state.owner_user_id != owner:
        raise ChatGPTAuthError("account_mismatch")
    return state


async def _save(state: ChatGPTState) -> None:
    try:
        encrypted = encrypt_secret(
            owner_user_id=state.owner_user_id,
            provider="chatgpt",
            secret=state.model_dump_json(),
        )
    except SecureCredentialStorageError as exc:
        raise ChatGPTAuthError(str(exc)) from None
    statement = (
        insert(ProviderCredentialModel)
        .values(
            owner_user_id=state.owner_user_id,
            provider="chatgpt",
            encrypted_secret=encrypted,
            key_version=1,
        )
        .on_conflict_do_update(
            constraint="uq_provider_credentials_owner_provider",
            set_={"encrypted_secret": encrypted, "key_version": 1},
        )
    )
    with ledger_owner_scope(state.owner_user_id):
        async with independent_session_scope(
            connection=_locked_connection.get()
        ) as session:
            await session.execute(statement)


def scoped_profile() -> tuple[str, str] | None:
    payload = resolve_provider_api_key("chatgpt")
    if not payload:
        return None
    try:
        state = ChatGPTState.model_validate_json(payload)
    except ValueError:
        raise ChatGPTAuthError("stored_credentials_invalid") from None
    if state.active_profile_id is None:
        return None
    profile = state.profile()
    return (state.owner_user_id, profile.id) if profile.sharing else None


def _safe_error(payload: Any, status: int) -> ChatGPTAuthError:
    error = payload.get("error") if isinstance(payload, dict) else None
    code = error.get("code") if isinstance(error, dict) else error
    allowed = {
        "invalid_grant",
        "invalid_client",
        "access_denied",
        "consent_required",
        "refresh_token_expired",
        "refresh_token_reused",
        "refresh_token_invalidated",
        "refresh_token_too_early",
        "subscription_sharing_usage_limit_exceeded",
        "subscription_sharing_usage_unavailable",
        "rate_limit_exceeded",
    }
    code = (
        code
        if isinstance(code, str) and code in allowed
        else ("reauth_required" if status == 401 else "provider_unavailable")
    )
    return ChatGPTAuthError(
        code, retryable=status >= 500 or code == "rate_limit_exceeded"
    )


async def _request(
    url: str, *, data: dict[str, str] | None = None, token: str | None = None
) -> dict[str, Any]:
    try:
        async with (
            asyncio.timeout(20),
            httpx.AsyncClient(
                timeout=15,
                follow_redirects=False,
            ) as client,
            client.stream(
                "POST" if data is not None else "GET",
                url,
                data=data,
                headers={
                    "Accept": "application/json",
                    **({"Authorization": f"Bearer {token}"} if token else {}),
                },
            ) as response,
        ):
            chunks = bytearray()
            async for chunk in response.aiter_bytes():
                chunks.extend(chunk)
                if len(chunks) > 2 * 1024 * 1024:
                    raise ChatGPTAuthError("invalid_provider_response")
            try:
                payload = json.loads(chunks) if chunks else {}
            except ValueError:
                raise ChatGPTAuthError(
                    "invalid_provider_response", retryable=True
                ) from None
            if not 200 <= response.status_code < 300:
                raise _safe_error(payload, response.status_code)
            if not isinstance(payload, dict):
                raise ChatGPTAuthError("invalid_provider_response")
            return payload
    except (httpx.TransportError, TimeoutError):
        raise ChatGPTAuthError("network_error", retryable=True) from None


async def _discovery() -> dict[str, Any]:
    config = await _request(f"{ISSUER}/.well-known/openid-configuration")
    if config.get("issuer") != ISSUER:
        raise ChatGPTAuthError("discovery_failed", retryable=True)
    for name in (
        "authorization_endpoint",
        "token_endpoint",
        "jwks_uri",
        "revocation_endpoint",
    ):
        endpoint = config.get(name)
        if name == "revocation_endpoint" and endpoint is None:
            continue
        if not isinstance(endpoint, str):
            raise ChatGPTAuthError("discovery_failed", retryable=True)
        parsed = urlsplit(endpoint)
        if (
            parsed.scheme != "https"
            or parsed.netloc != "auth.openai.com"
            or parsed.fragment
        ):
            raise ChatGPTAuthError("discovery_failed", retryable=True)
    return config


async def _verify_identity(
    token: str, client_id: str, *, nonce: str | None, received_at: float
) -> dict[str, Any]:
    try:
        config = await _discovery()
        keyset = await _request(config["jwks_uri"])
        header = jwt.get_unverified_header(token)
        keys = [
            key for key in keyset.get("keys", []) if key.get("kid") == header.get("kid")
        ]
        if len(keys) != 1:
            raise ChatGPTAuthError("identity_verification_unavailable", retryable=True)
        key = jwt.PyJWK.from_dict(keys[0], algorithm="RS256").key
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=ISSUER,
            options={
                "require": ["iss", "aud", "exp", "iat", "sub"],
                "verify_exp": False,
                "verify_iat": False,
            },
        )
        if (
            not isinstance(claims.get("sub"), str)
            or not claims["sub"]
            or any(
                type(claims[key]) not in (int, float) or not math.isfinite(claims[key])
                for key in ("exp", "iat")
            )
            or claims["exp"] <= received_at - 5
            or claims["iat"] > received_at + 5
            or (nonce is not None and claims.get("nonce") != nonce)
            or (claims.get("azp") is not None and claims["azp"] != client_id)
            or (
                isinstance(claims["aud"], list)
                and len(claims["aud"]) > 1
                and claims.get("azp") != client_id
            )
        ):
            raise ChatGPTAuthError("invalid_id_token")
        return claims
    except ChatGPTAuthError:
        raise
    except (jwt.PyJWTError, ValueError, TypeError, KeyError):
        raise ChatGPTAuthError("invalid_id_token") from None


def _tokens(
    payload: dict[str, Any],
    *,
    previous: ChatGPTProfile | None = None,
    nonce: str | None = None,
) -> PendingTokens:
    scope = payload.get("scope")
    if scope is None and previous is not None:
        scope = " ".join(previous.scopes)
    if not isinstance(scope, str):
        raise ChatGPTAuthError("invalid_token_response")
    scopes = scope.split()
    token = payload.get("access_token")
    received_at = time.time()
    credentials = None
    if token:
        lifetime = payload.get("expires_in")
        refresh = payload.get("refresh_token")
        if (
            not isinstance(token, str)
            or not isinstance(payload.get("token_type"), str)
            or payload["token_type"].lower() != "bearer"
            or (refresh is not None and not isinstance(refresh, str))
            or type(lifetime) not in (int, float)
            or not 0 < lifetime < 365 * 86400
            or (
                (previous is not None or "offline_access" in scopes)
                and (not isinstance(refresh, str) or not refresh)
            )
        ):
            raise ChatGPTAuthError("invalid_token_response")
        earliest = payload.get("earliest_refresh_at")
        if isinstance(earliest, str):
            try:
                parsed = datetime.fromisoformat(earliest.replace("Z", "+00:00"))
                earliest = parsed.timestamp() if parsed.tzinfo else None
            except ValueError:
                earliest = None
        credentials = Credentials(
            access_token=token,
            refresh_token=refresh,
            expires_at=received_at + lifetime,
            earliest_refresh_at=earliest
            if type(earliest) in (float, int) and math.isfinite(earliest)
            else None,
        )
    elif previous is not None or SHARING_SCOPE in scopes or "offline_access" in scopes:
        raise ChatGPTAuthError("invalid_token_response")
    id_token = payload.get("id_token")
    if (previous is None and not id_token) or (
        id_token is not None and (not isinstance(id_token, str) or not id_token)
    ):
        raise ChatGPTAuthError("invalid_id_token")
    return PendingTokens(
        credentials=credentials,
        scopes=scopes,
        id_token=id_token,
        received_at=received_at,
        nonce=nonce,
    )


async def _finish_pending(profile: ChatGPTProfile) -> None:
    pending = profile.pending
    if pending is None:
        return
    if pending.id_token:
        claims = await _verify_identity(
            pending.id_token,
            profile.client_id,
            nonce=pending.nonce,
            received_at=pending.received_at,
        )
        if profile.subject and claims["sub"] != profile.subject:
            raise ChatGPTAuthError("account_mismatch")
        profile.subject = claims["sub"]
        profile.email = (
            claims.get("email") if isinstance(claims.get("email"), str) else None
        )
        profile.name = (
            claims.get("name") if isinstance(claims.get("name"), str) else None
        )
        profile.id_token = pending.id_token
    profile.credentials = pending.credentials
    profile.scopes = pending.scopes
    profile.status = "connected"
    profile.pending = None


async def access_token(
    owner: str, profile_id: str, *, rejected_token: str | None = None
) -> str:
    if settings.runtime_mode != "local_app":
        raise ChatGPTAuthError("local_runtime_required")
    # A cancelled chat must not discard a refresh token already rotated by the
    # issuer. Finish the bounded transaction before propagating cancellation.
    task = asyncio.create_task(
        _access_token(owner, profile_id, rejected_token=rejected_token)
    )
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.gather(task, return_exceptions=True)
        raise


async def _apply_pending(state: ChatGPTState, profile: ChatGPTProfile) -> None:
    try:
        await _finish_pending(profile)
    except ChatGPTAuthError as exc:
        if exc.code in {"invalid_id_token", "account_mismatch"}:
            profile.status = "reauth_required"
            profile.credentials = profile.pending = None
            await _save(state)
        raise
    await _save(state)


async def _access_token(
    owner: str, profile_id: str, *, rejected_token: str | None = None
) -> str:
    async with _account_lock(owner):
        state = await _read(owner)
        profile = state.profile(profile_id)
        if profile.pending is not None:
            await _apply_pending(state, profile)
        if not profile.sharing:
            raise ChatGPTAuthError("plan_usage_not_authorized")
        credentials = profile.credentials
        assert credentials is not None
        needs_refresh = credentials.expires_at <= time.time() + 60
        if rejected_token is not None:
            needs_refresh = secrets.compare_digest(
                rejected_token, credentials.access_token
            )
        if not needs_refresh:
            return credentials.access_token
        if (
            credentials.earliest_refresh_at
            and time.time() < credentials.earliest_refresh_at
        ):
            if credentials.expires_at > time.time() and rejected_token is None:
                return credentials.access_token
            raise ChatGPTAuthError("refresh_token_too_early")
        if not credentials.refresh_token:
            raise ChatGPTAuthError("reauth_required")
        try:
            config = await _discovery()
            payload = await _request(
                config["token_endpoint"],
                data={
                    "grant_type": "refresh_token",
                    "client_id": profile.client_id,
                    "refresh_token": credentials.refresh_token,
                    "resource": RESOURCE,
                },
            )
            profile.pending = _tokens(payload, previous=profile)
            # Commit the rotation before JWKS/network verification; a later
            # outage/restart resumes verification without consuming the old grant.
            await _save(state)
            await _apply_pending(state, profile)
        except ChatGPTAuthError as exc:
            if exc.code in {
                "invalid_grant",
                "refresh_token_expired",
                "refresh_token_reused",
                "refresh_token_invalidated",
                "invalid_token_response",
                "invalid_id_token",
                "account_mismatch",
            }:
                profile.status = "reauth_required"
                profile.credentials = None
                profile.pending = None
                await _save(state)
            raise
        if not profile.sharing or profile.credentials is None:
            raise ChatGPTAuthError("plan_usage_not_authorized")
        return profile.credentials.access_token


async def list_models(owner: str, profile_id: str) -> list[dict[str, Any]]:
    if settings.inference_mode == "managed":
        return []
    token = await access_token(owner, profile_id)
    try:
        payload = await _request(f"{RESOURCE}/models", token=token)
    except ChatGPTAuthError as exc:
        if exc.code != "reauth_required":
            raise
        token = await access_token(owner, profile_id, rejected_token=token)
        payload = await _request(f"{RESOURCE}/models", token=token)
    models = payload.get("models")
    if not isinstance(models, list):
        raise ChatGPTAuthError("invalid_model_catalog", retryable=True)
    result = []
    for model in models:
        if not isinstance(model, dict) or model.get("visibility") != "list":
            continue
        if not all(
            isinstance(model.get(key), str) and 0 < len(model[key]) <= 200
            for key in ("slug", "display_name")
        ):
            raise ChatGPTAuthError("invalid_model_catalog")
        result.append(model)
    return result


async def connection_status(owner: str) -> dict[str, Any]:
    if settings.inference_mode == "managed":
        return {"available": False, "active_profile_id": None, "profiles": []}
    if settings.runtime_mode != "local_app":
        return {"available": False, "active_profile_id": None, "profiles": []}
    _require_secure_storage()
    state = await _read(owner)
    return {
        "available": settings.runtime_mode == "local_app",
        "active_profile_id": state.active_profile_id,
        "profiles": [
            {
                "id": p.id,
                "label": p.name or p.email or "ChatGPT",
                "email": p.email,
                "registration": p.client_id,
                "status": p.status,
                "sharing": p.sharing,
                "verification_pending": p.pending is not None,
            }
            for p in state.profiles
        ],
    }


async def select_profile(owner: str, profile_id: str) -> None:
    async with _account_lock(owner):
        state = await _read(owner)
        profile = state.profile(profile_id)
        if profile.pending:
            await _apply_pending(state, profile)
        if profile.status != "connected":
            raise ChatGPTAuthError("reauth_required")
        state.active_profile_id = profile.id
        await _save(state)


async def sign_out(owner: str, profile_id: str) -> bool:
    for attempt in tuple(_attempts.values()):
        if (
            attempt.owner == owner
            and attempt.profile_id == profile_id
            and attempt.status == "pending"
        ):
            await cancel_login(owner, attempt.id)
    async with _account_lock(owner):
        state = await _read(owner)
        profile = state.profile(profile_id)
        credentials = (
            profile.pending.credentials if profile.pending else profile.credentials
        )
        confirmed = credentials is None
        try:
            if credentials and credentials.refresh_token:
                config = await _discovery()
                endpoint = config.get("revocation_endpoint")
                if endpoint:
                    for attempt in range(2):
                        try:
                            await _request(
                                endpoint,
                                data={
                                    "token": credentials.refresh_token,
                                    "token_type_hint": "refresh_token",
                                    "client_id": profile.client_id,
                                },
                            )
                            confirmed = True
                            break
                        except ChatGPTAuthError as exc:
                            if not exc.retryable or attempt:
                                break
                            await asyncio.sleep(0.3)
        except ChatGPTAuthError:
            pass
        profile.credentials = None
        profile.id_token = None
        profile.pending = None
        profile.scopes = []
        profile.status = "disconnected"
        if state.active_profile_id == profile_id:
            state.active_profile_id = None
        await _save(state)
        return confirmed


@dataclass
class LoginAttempt:
    id: str
    owner: str
    profile_id: str | None
    state: str = field(repr=False)
    nonce: str = field(repr=False)
    verifier: str = field(repr=False)
    client_id: str | None = None
    status: str = "pending"
    error: str | None = None
    task: asyncio.Task[None] | None = field(default=None, repr=False)
    server: asyncio.Server | None = field(default=None, repr=False)
    created_at: float = field(default_factory=time.monotonic)


_attempts: dict[str, LoginAttempt] = {}


def login_status(owner: str, attempt_id: str) -> dict[str, Any]:
    attempt = _attempts.get(attempt_id)
    if attempt is None or attempt.owner != owner:
        raise ChatGPTAuthError("login_not_found")
    return {
        "id": attempt.id,
        "status": attempt.status,
        "error": attempt.error,
        "profile_id": attempt.profile_id,
    }


async def cancel_login(owner: str, attempt_id: str) -> None:
    login_status(owner, attempt_id)
    attempt = _attempts[attempt_id]
    if attempt.task and not attempt.task.done():
        attempt.task.cancel()
        await asyncio.gather(attempt.task, return_exceptions=True)
    # A task cancelled before its first step never enters complete()'s finally.
    if attempt.status == "pending":
        attempt.status = "cancelled"
    attempt.verifier = attempt.nonce = attempt.state = ""
    if attempt.server:
        attempt.server.close()
        await attempt.server.wait_closed()


async def start_login(
    owner: str, profile_id: str | None = None, *, reconsent: bool = False
) -> dict[str, str]:
    if settings.inference_mode == "managed":
        raise ChatGPTAuthError("managed_inference_enabled")
    if settings.runtime_mode != "local_app":
        raise ChatGPTAuthError("local_runtime_required")
    _require_secure_storage()
    for attempt_id, attempt in list(_attempts.items()):
        if time.monotonic() - attempt.created_at > 1200:
            await cancel_login(attempt.owner, attempt_id)
            del _attempts[attempt_id]
        elif attempt.owner == owner and attempt.status == "pending":
            await cancel_login(owner, attempt_id)
    async with _account_lock(owner):
        state = await _read(owner)
        previous = state.profile(profile_id) if profile_id else None
        if previous is None and len(state.profiles) >= 32:
            raise ChatGPTAuthError("too_many_accounts")
        await _save(state)  # Host ID is durable before any authorization.
    config = await _discovery()
    attempt = LoginAttempt(
        id=secrets.token_urlsafe(24),
        owner=owner,
        profile_id=profile_id,
        state=secrets.token_urlsafe(32),
        nonce=secrets.token_urlsafe(32),
        verifier=secrets.token_urlsafe(64),
        client_id=previous.client_id if previous else None,
    )
    callback: asyncio.Future[tuple[str, str]] = (
        asyncio.get_running_loop().create_future()
    )
    port = 0

    async def handle(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        status, body = "400 Bad Request", "Invalid sign-in callback."
        try:
            async with asyncio.timeout(10):
                raw = await reader.readuntil(b"\r\n\r\n")
            lines = raw.decode("ascii").split("\r\n")
            method, target, _ = lines[0].split(" ", 2)
            hosts = [
                line.partition(":")[2].strip()
                for line in lines[1:]
                if line.lower().startswith("host:")
            ]
            url = urlsplit(target)
            params = parse_qs(url.query, keep_blank_values=True)
            if (
                method != "GET"
                or hosts != [f"127.0.0.1:{port}"]
                or url.netloc
                or url.path != "/auth/callback"
                or callback.done()
                or len(params.get("state", [])) != 1
                or not secrets.compare_digest(params["state"][0], attempt.state)
            ):
                return
            if "error" in params:
                callback.set_exception(ChatGPTAuthError("access_denied"))
            else:
                code = params.get("code", [])
                ids = params.get("client_id", [])
                client_id = ids[0] if len(ids) == 1 else attempt.client_id
                if (
                    len(code) != 1
                    or not code[0]
                    or len(ids) > 1
                    or not client_id
                    or not _CLIENT_ID.fullmatch(client_id)
                    or client_id == "dynamic_agent_client"
                    or (attempt.client_id and client_id != attempt.client_id)
                ):
                    callback.set_exception(ChatGPTAuthError("registration_incomplete"))
                else:
                    callback.set_result((code[0], client_id))
            status = "200 OK"
            body = (
                "Return to Vestry. Your ChatGPT connection is being verified. "
                "You may close this tab."
            )
        except (
            ValueError,
            UnicodeError,
            asyncio.LimitOverrunError,
            asyncio.IncompleteReadError,
            TimeoutError,
        ):
            pass
        finally:
            # Remove the authorization code from browser history. The only
            # permitted script is this fixed, hashed history replacement.
            script = "history.replaceState(null,'','/auth/callback');"
            script_hash = base64.b64encode(
                hashlib.sha256(script.encode()).digest()
            ).decode()
            data = (
                "<!doctype html><html lang='en'><meta charset='utf-8'>"
                "<title>Vestry · ChatGPT</title>"
                f"<script>{script}</script><p>{body}</p></html>"
            ).encode()
            writer.write(
                (
                    f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\n"
                    "Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
                    "Content-Security-Policy: default-src 'none'; "
                    f"script-src 'sha256-{script_hash}'; "
                    "frame-ancestors 'none'; base-uri 'none'\r\n"
                    f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n"
                ).encode()
                + data
            )
            try:
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

    try:
        attempt.server = await asyncio.start_server(
            handle, "127.0.0.1", 0, limit=16_384
        )
    except OSError:
        raise ChatGPTAuthError("callback_unavailable", retryable=True) from None
    port = attempt.server.sockets[0].getsockname()[1]
    redirect_uri = f"http://127.0.0.1:{port}/auth/callback"
    params = {
        "client_id": attempt.client_id or "dynamic_agent_client",
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "scope": SCOPES,
        "resource": RESOURCE,
        "state": attempt.state,
        "nonce": attempt.nonce,
        "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(
            hashlib.sha256(attempt.verifier.encode()).digest()
        )
        .decode()
        .rstrip("="),
        "ext_agent_host_id": state.host_id,
    }
    if previous is None:
        params["agent_name_hint"] = "Vestry"
    elif previous.email:
        params["login_hint"] = previous.email
    if reconsent:
        params["prompt"] = "consent"

    async def exchange(code: str, client_id: str) -> None:
        async with _account_lock(owner):
            saved = await _read(owner)
            profile = (
                saved.profile(profile_id)
                if profile_id
                else ChatGPTProfile(id=str(uuid.uuid4()), client_id=client_id)
            )
            if profile_id is None:
                saved.profiles.append(profile)
            attempt.profile_id = profile.id
            await _save(saved)  # Keep registration if code exchange fails.
            payload = await _request(
                config["token_endpoint"],
                data={
                    "grant_type": "authorization_code",
                    "client_id": client_id,
                    "code": code,
                    "code_verifier": attempt.verifier,
                    "redirect_uri": redirect_uri,
                    "resource": RESOURCE,
                },
            )
            profile.pending = _tokens(payload, nonce=attempt.nonce)
            await _save(saved)
            await _apply_pending(saved, profile)
            saved.active_profile_id = profile.id
            await _save(saved)

    async def complete() -> None:
        try:
            async with asyncio.timeout(600):
                code, client_id = await callback
                transaction = asyncio.create_task(exchange(code, client_id))
                try:
                    await asyncio.shield(transaction)
                except asyncio.CancelledError:
                    # Authorization has reached its commit point. Preserve the
                    # issued grant and report the completed connection; logout
                    # waits for this commit before revoking it.
                    await transaction
                attempt.status = "completed"
        except asyncio.CancelledError:
            attempt.status = "cancelled"
        except TimeoutError:
            attempt.status, attempt.error = "failed", "login_expired"
        except ChatGPTAuthError as exc:
            attempt.status, attempt.error = "failed", exc.code
        except Exception:
            attempt.status, attempt.error = "failed", "connection_failed"
        finally:
            attempt.verifier = attempt.nonce = attempt.state = ""
            if attempt.server:
                attempt.server.close()
                await attempt.server.wait_closed()

    _attempts[attempt.id] = attempt
    attempt.task = asyncio.create_task(complete(), name="chatgpt-sign-in")
    return {
        "id": attempt.id,
        "authorization_url": config["authorization_endpoint"] + "?" + urlencode(params),
    }


async def close_login_attempts() -> None:
    for attempt in tuple(_attempts.values()):
        await cancel_login(attempt.owner, attempt.id)
    _attempts.clear()
