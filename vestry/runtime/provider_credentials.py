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

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from vestry.config import settings
from vestry.ledger.db import session_scope
from vestry.ledger.models import ProviderCredentialModel
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger

logger = get_logger(__name__)

ProviderName = Literal["xai", "gemini", "deepseek", "qwen", "glm", "voyage"]
SUPPORTED_PROVIDERS: tuple[ProviderName, ...] = (
    "xai",
    "gemini",
    "deepseek",
    "qwen",
    "glm",
    "voyage",
)
UserManagedProviderName = ProviderName
USER_MANAGED_PROVIDERS: tuple[UserManagedProviderName, ...] = (
    "xai",
    "gemini",
    "deepseek",
    "qwen",
    "glm",
    "voyage",
)
MeteredProviderName = Literal["deepseek", "glm", "voyage"]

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
    return cast(UserManagedProviderName, normalized)


@dataclass(frozen=True, slots=True)
class MeteredProviderCredential:
    """Resolved local credential plus the account identity used for telemetry."""

    provider: MeteredProviderName
    api_key: str
    provider_account_id: str
    credential_source: Literal["actor", "explicit", "deployment"]


def _master_key() -> bytes:
    raw = (settings.provider_credential_encryption_key or "").strip()
    if not raw and settings.ledger_db_mode == "local":
        raw = _local_master_key()
    if not raw:
        raise RuntimeError("Per-user provider credential encryption is not configured")
    try:
        key = base64.urlsafe_b64decode(raw.encode("ascii"))
    except Exception as exc:
        raise RuntimeError("Provider credential encryption key is invalid") from exc
    if len(key) != 32:
        raise RuntimeError("Provider credential encryption key must decode to 32 bytes")
    return key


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
    payload = AESGCM(_master_key()).encrypt(
        nonce, secret.encode("utf-8"), _aad(owner_user_id, provider)
    )
    return base64.urlsafe_b64encode(nonce + payload).decode("ascii")


def decrypt_secret(*, owner_user_id: str, provider: ProviderName, payload: str) -> str:
    raw = base64.urlsafe_b64decode(payload.encode("ascii"))
    if len(raw) < 29:
        raise RuntimeError("Stored provider credential is invalid")
    plaintext = AESGCM(_master_key()).decrypt(
        raw[:12], raw[12:], _aad(owner_user_id, provider)
    )
    return plaintext.decode("utf-8")


async def credential_status(owner_user_id: str) -> dict[ProviderName, bool]:
    with ledger_owner_scope(owner_user_id):
        async with session_scope() as session:
            rows = await session.execute(
                select(ProviderCredentialModel.provider).where(
                    ProviderCredentialModel.owner_user_id == owner_user_id
                )
            )
    configured = {str(value) for value in rows.scalars().all()}
    return {provider: provider in configured for provider in USER_MANAGED_PROVIDERS}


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


def _deployment_env_secrets() -> dict[UserManagedProviderName, str]:
    """Provider keys configured through the process environment / settings."""

    candidates: dict[UserManagedProviderName, str | None] = {
        "xai": settings.xai_api_key or settings.grok_api_key,
        "gemini": settings.gemini_api_key,
        "deepseek": settings.deepseek_api_key,
        "qwen": settings.qwen_api_key,
        "glm": settings.glm_api_key,
        "voyage": settings.voyage_api_key,
    }
    return {
        provider: value.strip()
        for provider, value in candidates.items()
        if value and value.strip()
    }


async def register_env_credentials_for_owner(owner_user_id: str) -> list[str]:
    """Seed missing stored credentials from environment keys for one owner.

    Bound actor scopes never fall back to environment keys, so an install whose
    keys only live in the environment would see every provider gated off in the
    picker while turns fail as disabled. Registering those keys as the owner's
    stored credentials keeps a single resolution rule (stored credential or
    nothing). Keys the user already stored are never overwritten.
    """

    env_secrets = _deployment_env_secrets()
    if not env_secrets:
        return []
    status = await credential_status(owner_user_id)
    registered: list[str] = []
    for provider, secret in env_secrets.items():
        if status.get(provider):
            continue
        await store_credential(owner_user_id, provider, secret)
        registered.append(provider)
    return registered


async def seed_env_credentials_for_owner(owner_user_id: str, *, stage: str) -> None:
    """Best-effort env-key registration: log the outcome, never raise.

    Both seeding entry points (app startup for an existing owner, first-login
    workspace claim for a fresh install) share this wrapper so the log
    contract and failure policy live in one place.
    """

    try:
        registered = await register_env_credentials_for_owner(owner_user_id)
    except Exception as exc:
        logger.warning(
            "local_env_provider_credentials_failed",
            error=str(exc),
            stage=stage,
        )
        return
    if registered:
        logger.info(
            "local_env_provider_credentials_registered",
            providers=registered,
            stage=stage,
        )


async def load_actor_provider_credentials(owner_user_id: str) -> dict[str, str]:
    with ledger_owner_scope(owner_user_id):
        async with session_scope() as session:
            result = await session.execute(
                select(ProviderCredentialModel).where(
                    ProviderCredentialModel.owner_user_id == owner_user_id
                )
            )
            rows = tuple(result.scalars().all())
    return {
        row.provider: decrypt_secret(
            owner_user_id=owner_user_id,
            provider=normalize_provider(row.provider),
            payload=row.encrypted_secret,
        )
        for row in rows
    }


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
    account_id = provider_account_id.strip()
    if not account_id:
        raise RuntimeError(f"{provider} usage account id is not configured")
    if len(account_id) > 128:
        raise RuntimeError(f"{provider} usage account id exceeds 128 characters")
    if explicit:
        source: Literal["actor", "explicit", "deployment"] = "explicit"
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
    "register_env_credentials_for_owner",
    "resolve_metered_provider_credential",
    "resolve_provider_api_key",
    "seed_env_credentials_for_owner",
    "store_credential",
]
