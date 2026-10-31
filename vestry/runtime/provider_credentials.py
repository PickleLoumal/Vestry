"""Deep module for encrypted, actor-scoped AI provider credentials.

The public surface is deliberately small: store/clear/status, load an actor's
credentials, bind them to a runtime context, and resolve one provider key.
Bound user contexts never fall back to process-wide deployment credentials.
"""

from __future__ import annotations

import base64
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from vestry.config import settings
from vestry.ledger.db import session_scope
from vestry.ledger.models import ProviderCredentialModel
from vestry.ledger.tenancy import ledger_owner_scope

ProviderName = Literal[
    "xai", "gemini", "deepseek", "qwen", "glm", "typesafe", "openai", "chatgpt"
]
SUPPORTED_PROVIDERS: tuple[ProviderName, ...] = (
    "xai",
    "gemini",
    "deepseek",
    "qwen",
    "glm",
    "typesafe",
    "openai",
    "chatgpt",
)
UserManagedProviderName = Literal[
    "xai", "gemini", "deepseek", "qwen", "glm", "typesafe", "openai"
]
USER_MANAGED_PROVIDERS: tuple[UserManagedProviderName, ...] = (
    "xai",
    "gemini",
    "deepseek",
    "qwen",
    "glm",
    "typesafe",
    "openai",
)
MeteredProviderName = Literal["deepseek", "glm"]

_UNBOUND = object()
_credentials_var: ContextVar[Mapping[str, str] | object] = ContextVar(
    "provider_credentials", default=_UNBOUND
)


def normalize_provider(provider: str) -> ProviderName:
    value = provider.strip().lower()
    aliases = {"grok": "xai", "zai": "glm", "zhipu": "glm"}
    value = aliases.get(value, value)
    if value not in SUPPORTED_PROVIDERS:
        raise ValueError(f"Unsupported provider: {provider}")
    return cast(ProviderName, value)


def normalize_user_managed_provider(provider: str) -> UserManagedProviderName:
    normalized = normalize_provider(provider)
    if normalized not in USER_MANAGED_PROVIDERS:
        raise ValueError("ChatGPT credentials are managed by OAuth sign-in")
    return cast(UserManagedProviderName, normalized)


@dataclass(frozen=True, slots=True)
class MeteredProviderCredential:
    """Resolved local credential plus the account identity used for telemetry."""

    provider: MeteredProviderName
    api_key: str
    provider_account_id: str
    credential_source: Literal["actor", "explicit", "deployment"]


class SecureCredentialStorageError(RuntimeError):
    """Safe error codes for an unavailable OS key or unreadable OAuth state."""


def _master_key(provider: ProviderName = "openai") -> bytes:
    oauth = provider == "chatgpt"
    raw = (
        settings.chatgpt_credential_encryption_key
        if oauth
        else settings.provider_credential_encryption_key
    ) or ""
    raw = raw.strip()
    if oauth and not raw:
        raise SecureCredentialStorageError("secure_storage_unavailable")
    if not raw and settings.ledger_db_mode == "local":
        raw = _local_master_key()
    if not raw:
        raise RuntimeError("Per-user provider credential encryption is not configured")
    try:
        key = base64.urlsafe_b64decode(raw.encode("ascii"))
    except Exception as exc:
        if oauth:
            raise SecureCredentialStorageError("secure_storage_unavailable") from None
        raise RuntimeError("Provider credential encryption key is invalid") from exc
    if len(key) != 32:
        if oauth:
            raise SecureCredentialStorageError("secure_storage_unavailable")
        raise RuntimeError("Provider credential encryption key must decode to 32 bytes")
    return key


def require_chatgpt_secure_storage() -> None:
    _master_key("chatgpt")


def _local_master_key() -> str:
    """Provision a stable private key for browser-based local development."""
    root = Path(settings.user_avatar_upload_root).expanduser().resolve().parent
    root.mkdir(parents=True, exist_ok=True)
    key_file = root / ".provider_credential_key"
    try:
        value = key_file.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        value = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
        try:
            with key_file.open("x", encoding="utf-8") as handle:
                handle.write(value + "\n")
        except FileExistsError:
            value = key_file.read_text(encoding="utf-8").strip()
    key_file.chmod(0o600)
    if not value:
        raise RuntimeError("Local provider credential encryption key is empty")
    return value


def _aad(owner_user_id: str, provider: ProviderName) -> bytes:
    return f"vestry-provider-credential:v1:{owner_user_id}:{provider}".encode()


def encrypt_secret(*, owner_user_id: str, provider: ProviderName, secret: str) -> str:
    nonce = os.urandom(12)
    payload = AESGCM(_master_key(provider)).encrypt(
        nonce, secret.encode("utf-8"), _aad(owner_user_id, provider)
    )
    return base64.urlsafe_b64encode(nonce + payload).decode("ascii")


def decrypt_secret(*, owner_user_id: str, provider: ProviderName, payload: str) -> str:
    key = _master_key(provider)
    try:
        raw = base64.urlsafe_b64decode(payload.encode("ascii"))
        if len(raw) < 29:
            raise ValueError("Stored provider credential is invalid")
        plaintext = AESGCM(key).decrypt(
            raw[:12], raw[12:], _aad(owner_user_id, provider)
        )
        return plaintext.decode("utf-8")
    except (ValueError, InvalidTag):
        if provider == "chatgpt":
            raise SecureCredentialStorageError(
                "stored_credentials_unavailable"
            ) from None
        raise


async def credential_status(owner_user_id: str) -> dict[ProviderName, bool]:
    with ledger_owner_scope(owner_user_id):
        async with session_scope() as session:
            rows = await session.execute(
                select(ProviderCredentialModel.provider).where(
                    ProviderCredentialModel.owner_user_id == owner_user_id
                )
            )
    configured = {str(value) for value in rows.scalars().all()}
    result = {provider: provider in configured for provider in USER_MANAGED_PROVIDERS}
    result["chatgpt"] = False
    if "chatgpt" in configured:
        from vestry.runtime.chatgpt_auth import ChatGPTAuthError, connection_status

        try:
            state = await connection_status(owner_user_id)
        except ChatGPTAuthError:
            return result
        result["chatgpt"] = state["available"] and any(
            profile["id"] == state["active_profile_id"] and profile["sharing"]
            for profile in state["profiles"]
        )
    return result


async def store_credential(owner_user_id: str, provider: str, secret: str) -> None:
    normalized = normalize_user_managed_provider(provider)
    value = secret.strip()
    if not value:
        raise ValueError("API key must not be blank")
    encrypted = encrypt_secret(
        owner_user_id=owner_user_id, provider=normalized, secret=value
    )
    statement = insert(ProviderCredentialModel).values(
        owner_user_id=owner_user_id,
        provider=normalized,
        encrypted_secret=encrypted,
        key_version=1,
    )
    statement = statement.on_conflict_do_update(
        constraint="uq_provider_credentials_owner_provider",
        set_={"encrypted_secret": encrypted, "key_version": 1},
    )
    with ledger_owner_scope(owner_user_id):
        async with session_scope() as session:
            await session.execute(statement)


async def clear_credential(owner_user_id: str, provider: str) -> None:
    normalized = normalize_user_managed_provider(provider)
    with ledger_owner_scope(owner_user_id):
        async with session_scope() as session:
            await session.execute(
                delete(ProviderCredentialModel).where(
                    ProviderCredentialModel.owner_user_id == owner_user_id,
                    ProviderCredentialModel.provider == normalized,
                )
            )


async def load_actor_provider_credentials(owner_user_id: str) -> dict[str, str]:
    if settings.inference_mode == "managed":
        return {}
    with ledger_owner_scope(owner_user_id):
        async with session_scope() as session:
            result = await session.execute(
                select(ProviderCredentialModel).where(
                    ProviderCredentialModel.provider.in_(SUPPORTED_PROVIDERS),
                    ProviderCredentialModel.owner_user_id == owner_user_id,
                )
            )
            rows = tuple(result.scalars().all())
    credentials = {}
    for row in rows:
        try:
            credentials[row.provider] = decrypt_secret(
                owner_user_id=owner_user_id,
                provider=normalize_provider(row.provider),
                payload=row.encrypted_secret,
            )
        except SecureCredentialStorageError:
            # Keychain failure cannot disable independent API-key providers.
            # The ChatGPT status endpoint exposes a specific recovery message.
            continue
    return credentials


@contextmanager
def provider_credentials_scope(credentials: Mapping[str, str]) -> Iterator[None]:
    token = _credentials_var.set(dict(credentials))
    try:
        yield
    finally:
        _credentials_var.reset(token)


def resolve_provider_api_key(
    provider: str,
    *,
    explicit: str | None = None,
    deployment_fallback: str | None = None,
) -> str | None:
    if settings.inference_mode == "managed":
        from vestry.runtime.online_session import online_token

        if provider == "chatgpt":
            return None  # Personal OAuth state is never a platform credential.
        # In managed mode this is a Vestry access credential, never an upstream
        # key. The inference HTTP boundary only sends it to our cloud endpoint.
        return online_token() if settings.inference_gateway_url else None
    if explicit:
        return explicit
    normalized = normalize_provider(provider)
    scoped = _credentials_var.get()
    if scoped is _UNBOUND:
        return deployment_fallback
    return cast(Mapping[str, str], scoped).get(normalized)


def provider_credentials_bound() -> bool:
    return _credentials_var.get() is not _UNBOUND


def resolve_metered_provider_credential(
    provider: MeteredProviderName,
    *,
    explicit: str | None = None,
    deployment_fallback: str | None = None,
    provider_account_id: str,
) -> MeteredProviderCredential | None:
    """Resolve BYOK first, with env fallback only outside an actor scope."""

    key = resolve_provider_api_key(
        provider,
        explicit=explicit,
        deployment_fallback=deployment_fallback,
    )
    if key is None:
        return None
    account_id = (
        f"vestry-managed:{provider}"
        if settings.inference_mode == "managed"
        else provider_account_id.strip()
    )
    if not account_id:
        raise RuntimeError(f"{provider} usage account id is not configured")
    if len(account_id) > 128:
        raise RuntimeError(f"{provider} usage account id exceeds 128 characters")
    if settings.inference_mode == "managed":
        source: Literal["actor", "explicit", "deployment"] = "deployment"
    elif explicit:
        source = "explicit"
    elif provider_credentials_bound():
        source = "actor"
    else:
        source = "deployment"
    return MeteredProviderCredential(
        provider=provider,
        api_key=key,
        provider_account_id=account_id,
        credential_source=source,
    )


__all__ = [
    "SUPPORTED_PROVIDERS",
    "USER_MANAGED_PROVIDERS",
    "MeteredProviderCredential",
    "clear_credential",
    "credential_status",
    "decrypt_secret",
    "encrypt_secret",
    "load_actor_provider_credentials",
    "normalize_provider",
    "normalize_user_managed_provider",
    "provider_credentials_bound",
    "provider_credentials_scope",
    "resolve_metered_provider_credential",
    "resolve_provider_api_key",
    "store_credential",
]
