from __future__ import annotations

import base64
import stat
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from cryptography.exceptions import InvalidTag

from vestry.config import settings
from vestry.infrastructure.clients import xai_responses
from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
from vestry.infrastructure.clients.qwen_responses import QwenResponsesClient
from vestry.infrastructure.clients.xai_responses import XAIResponsesClient
from vestry.runtime import provider_credentials as credentials
from vestry.runtime.provider_credentials import (
    SecureCredentialStorageError,
    _local_master_key,
    decrypt_secret,
    encrypt_secret,
    normalize_user_managed_provider,
    provider_credentials_scope,
    resolve_metered_provider_credential,
    resolve_provider_api_key,
)


def _install_master_key(monkeypatch: pytest.MonkeyPatch) -> None:
    key = base64.urlsafe_b64encode(b"k" * 32).decode("ascii")
    monkeypatch.setattr(settings, "provider_credential_encryption_key", key)


def test_local_master_key_repairs_existing_file_permissions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    upload_root = tmp_path / "uploads"
    key_file = tmp_path / ".provider_credential_key"
    value = base64.urlsafe_b64encode(b"k" * 32).decode("ascii")
    key_file.write_text(value + "\n", encoding="utf-8")
    key_file.chmod(0o644)
    monkeypatch.setattr(settings, "user_avatar_upload_root", str(upload_root))

    assert _local_master_key() == value
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600


def test_encrypted_secret_is_bound_to_owner_and_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_master_key(monkeypatch)
    payload = encrypt_secret(owner_user_id="user-a", provider="xai", secret="secret-a")

    assert (
        decrypt_secret(owner_user_id="user-a", provider="xai", payload=payload)
        == "secret-a"
    )
    with pytest.raises(InvalidTag):
        decrypt_secret(owner_user_id="user-b", provider="xai", payload=payload)
    with pytest.raises(InvalidTag):
        decrypt_secret(owner_user_id="user-a", provider="gemini", payload=payload)


def test_bound_user_never_falls_back_to_deployment_key() -> None:
    assert (
        resolve_provider_api_key("xai", deployment_fallback="deployment-key")
        == "deployment-key"
    )
    with provider_credentials_scope({}):
        assert (
            resolve_provider_api_key("xai", deployment_fallback="deployment-key")
            is None
        )
    with provider_credentials_scope({"xai": "user-a-key"}):
        assert resolve_provider_api_key("xai") == "user-a-key"
        with provider_credentials_scope({"xai": "user-b-key"}):
            assert resolve_provider_api_key("xai") == "user-b-key"
        assert resolve_provider_api_key("xai") == "user-a-key"


def test_chatgpt_requires_separate_os_wrapping_key(monkeypatch, tmp_path):
    _install_master_key(monkeypatch)
    monkeypatch.setattr(settings, "chatgpt_credential_encryption_key", None)
    monkeypatch.setattr(settings, "ledger_db_mode", "local")
    monkeypatch.setattr(settings, "user_avatar_upload_root", str(tmp_path / "uploads"))
    with pytest.raises(
        SecureCredentialStorageError, match="secure_storage_unavailable"
    ):
        encrypt_secret(
            owner_user_id="user-a", provider="chatgpt", secret="synthetic-refresh"
        )
    assert not (tmp_path / ".provider_credential_key").exists()
    key = base64.urlsafe_b64encode(b"o" * 32).decode()
    monkeypatch.setattr(settings, "chatgpt_credential_encryption_key", key)
    payload = encrypt_secret(
        owner_user_id="user-a", provider="chatgpt", secret="synthetic-refresh"
    )
    assert (
        decrypt_secret(owner_user_id="user-a", provider="chatgpt", payload=payload)
        == "synthetic-refresh"
    )
    with pytest.raises(
        SecureCredentialStorageError, match="stored_credentials_unavailable"
    ):
        decrypt_secret(owner_user_id="user-b", provider="chatgpt", payload=payload)
    monkeypatch.setattr(
        settings,
        "chatgpt_credential_encryption_key",
        settings.provider_credential_encryption_key,
    )
    with pytest.raises(
        SecureCredentialStorageError, match="stored_credentials_unavailable"
    ):
        decrypt_secret(owner_user_id="user-a", provider="chatgpt", payload=payload)


@pytest.mark.asyncio
async def test_locked_chatgpt_keychain_does_not_disable_api_key_accounts(monkeypatch):
    _install_master_key(monkeypatch)
    monkeypatch.setattr(settings, "chatgpt_credential_encryption_key", None)
    rows = [
        SimpleNamespace(provider="chatgpt", encrypted_secret="unavailable-ciphertext"),
        SimpleNamespace(
            provider="openai",
            encrypted_secret=encrypt_secret(
                owner_user_id="user-a", provider="openai", secret="synthetic-api-key"
            ),
        ),
    ]

    class Session:
        async def execute(self, _statement):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    @asynccontextmanager
    async def session():
        yield Session()

    monkeypatch.setattr(credentials, "session_scope", session)
    assert await credentials.load_actor_provider_credentials("user-a") == {
        "openai": "synthetic-api-key"
    }


def test_cached_deepseek_client_resolves_the_current_actor_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "deepseek_api_key", "platform-deepseek-key")
    monkeypatch.setattr(
        settings,
        "deepseek_provider_account_id",
        "deepseek-platform-default",
    )
    client = DeepSeekResponsesClient()

    with provider_credentials_scope({"deepseek": "user-a-key"}):
        credential = client._credential()

    assert credential is not None
    assert credential.api_key == "user-a-key"
    assert credential.provider_account_id == "deepseek-platform-default"
    assert credential.credential_source == "actor"


def test_cached_qwen_client_resolves_the_current_actor_key() -> None:
    client = QwenResponsesClient()

    with provider_credentials_scope({"qwen": "user-a-key"}):
        assert client._headers()["Authorization"] == "Bearer user-a-key"
    with provider_credentials_scope({"qwen": "user-b-key"}):
        assert client._headers()["Authorization"] == "Bearer user-b-key"


@pytest.mark.parametrize("provider", ["deepseek", "glm"])
def test_metered_providers_accept_actor_byok_scope(provider: str) -> None:
    with provider_credentials_scope({provider: "legacy-user-key"}):
        credential = resolve_metered_provider_credential(
            provider,  # type: ignore[arg-type]
            deployment_fallback="deployment-key",
            provider_account_id=f"{provider}-usage",
        )
        assert credential is not None
        assert credential.api_key == "legacy-user-key"
        assert credential.credential_source == "actor"
        assert normalize_user_managed_provider(provider) == provider


@pytest.mark.asyncio
async def test_cached_xai_client_uses_the_current_users_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: list[str | None] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        observed.append(request.headers.get("authorization"))
        return httpx.Response(200, json={"id": "r", "output": [], "usage": {}})

    async def ignore_usage(**_kwargs) -> None:
        return None

    monkeypatch.setattr(xai_responses, "record_ai_usage", ignore_usage)
    client = XAIResponsesClient()
    client._http = httpx.AsyncClient(
        base_url="https://api.x.ai/v1",
        transport=httpx.MockTransport(handler),
    )
    try:
        with provider_credentials_scope({"xai": "user-a-key"}):
            await client.create(model="grok", input="a")
        with provider_credentials_scope({"xai": "user-b-key"}):
            await client.create(model="grok", input="b")
    finally:
        await client.close()

    assert observed == ["Bearer user-a-key", "Bearer user-b-key"]
