from __future__ import annotations

import base64
import stat

import httpx
import pytest
from cryptography.exceptions import InvalidTag

from vestry.config import settings
from vestry.infrastructure.clients import xai_responses
from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
from vestry.infrastructure.clients.qwen_responses import QwenResponsesClient
from vestry.infrastructure.clients.xai_responses import XAIResponsesClient
from vestry.runtime.provider_credentials import (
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
    monkeypatch: pytest.MonkeyPatch, tmp_path,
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


@pytest.mark.parametrize("provider", ["deepseek", "glm", "voyage"])
def test_all_local_providers_accept_actor_byok_scope(provider: str) -> None:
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
async def test_env_credentials_register_only_missing_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime import provider_credentials as pc

    monkeypatch.setattr(settings, "xai_api_key", "env-xai")
    monkeypatch.setattr(settings, "grok_api_key", None)
    monkeypatch.setattr(settings, "gemini_api_key", None)
    monkeypatch.setattr(settings, "deepseek_api_key", "  ")
    monkeypatch.setattr(settings, "qwen_api_key", "env-qwen")
    monkeypatch.setattr(settings, "glm_api_key", None)
    monkeypatch.setattr(settings, "voyage_api_key", None)

    async def fake_status(owner_user_id: str) -> dict[str, bool]:
        assert owner_user_id == "owner-1"
        return {provider: provider == "xai" for provider in pc.USER_MANAGED_PROVIDERS}

    stored: list[tuple[str, str, str]] = []

    async def fake_store(owner_user_id: str, provider: str, secret: str) -> None:
        stored.append((owner_user_id, provider, secret))

    monkeypatch.setattr(pc, "credential_status", fake_status)
    monkeypatch.setattr(pc, "store_credential", fake_store)

    registered = await pc.register_env_credentials_for_owner("owner-1")

    # xai stays user-owned (already stored); blank/absent env keys are skipped.
    assert registered == ["qwen"]
    assert stored == [("owner-1", "qwen", "env-qwen")]


@pytest.mark.asyncio
async def test_env_credentials_noop_without_any_env_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime import provider_credentials as pc

    for field in (
        "xai_api_key",
        "grok_api_key",
        "gemini_api_key",
        "deepseek_api_key",
        "qwen_api_key",
        "glm_api_key",
        "voyage_api_key",
    ):
        monkeypatch.setattr(settings, field, None)

    async def unexpected(*_args, **_kwargs):
        raise AssertionError("no credential I/O expected without env keys")

    monkeypatch.setattr(pc, "credential_status", unexpected)
    monkeypatch.setattr(pc, "store_credential", unexpected)

    assert await pc.register_env_credentials_for_owner("owner-1") == []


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
