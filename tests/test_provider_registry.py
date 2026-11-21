from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from vestry.runtime.providers.base import ProviderDefaults, ProviderRegistry
from vestry.runtime.providers.contracts import ProviderName


class _Client:
    def __init__(self, label: str, *, enabled: bool = True) -> None:
        self.label = label
        self.enabled = enabled
        self.closed = False
        self.warmed = False

    async def prewarm_transport(self) -> None:
        self.warmed = True

    async def close(self) -> None:
        self.closed = True

    async def create(self, **_kwargs: Any) -> dict[str, str]:
        return {"label": self.label}


def _registry(
    *,
    default_provider: ProviderName | str | None = ProviderName.XAI,
    xai: _Client | None = None,
    gemini: _Client | None = None,
    glm: _Client | None = None,
    deepseek: _Client | None = None,
    qwen: _Client | None = None,
    qwen_context_window_override: int | None = None,
    glm_fresh_chain_fallback_model: str | None = "glm-fallback-test",
    deepseek_thinking_output_token_floor: int = 32_768,
    qwen_thinking_output_token_floor: int = 81_920,
) -> ProviderRegistry:
    return ProviderRegistry(
        defaults=ProviderDefaults(
            default_provider=default_provider,
            xai_model="grok-test",
            gemini_model="gemini-test",
            glm_model="glm-test",
            deepseek_model="deepseek-test",
            qwen_model="qwen-test",
            qwen_context_window_override=qwen_context_window_override,
            glm_fresh_chain_fallback_model=glm_fresh_chain_fallback_model,
            deepseek_thinking_output_token_floor=(deepseek_thinking_output_token_floor),
            qwen_thinking_output_token_floor=qwen_thinking_output_token_floor,
        ),
        xai_factory=lambda: xai or _Client("xai"),
        gemini_factory=lambda: gemini or _Client("gemini"),
        glm_factory=lambda: glm or _Client("glm"),
        deepseek_factory=lambda: deepseek or _Client("deepseek"),
        qwen_factory=lambda: qwen or _Client("qwen"),
    )


@pytest.mark.asyncio
async def test_registry_prewarms_only_enabled_provider_transports() -> None:
    xai = _Client("xai")
    gemini = _Client("gemini", enabled=False)
    glm = _Client("glm")
    deepseek = _Client("deepseek")
    qwen = _Client("qwen")
    registry = _registry(
        xai=xai,
        gemini=gemini,
        glm=glm,
        deepseek=deepseek,
        qwen=qwen,
    )

    statuses = await registry.prewarm_transports()

    assert statuses == {
        "xai": "warmed",
        "gemini": "disabled",
        "glm": "warmed",
        "deepseek": "warmed",
        "qwen": "warmed",
        "openai": "disabled",
        "chatgpt": "disabled",
    }
    assert xai.warmed is True
    assert gemini.warmed is False
    assert glm.warmed is True
    assert deepseek.warmed is True
    assert qwen.warmed is True


@pytest.mark.asyncio
async def test_registry_prewarm_isolates_client_initialization_failure(
    tmp_path: Path,
) -> None:
    from vestry.infrastructure.clients.qwen_responses import QwenResponsesClient

    xai = _Client("xai")
    gemini = _Client("gemini")
    glm = _Client("glm")
    deepseek = _Client("deepseek")
    registry = ProviderRegistry(
        xai_factory=lambda: xai,
        gemini_factory=lambda: gemini,
        glm_factory=lambda: glm,
        deepseek_factory=lambda: deepseek,
        qwen_factory=lambda: QwenResponsesClient(
            api_key="test-key", verify=str(tmp_path / "missing-ca.pem")
        ),
    )

    statuses = await registry.prewarm_transports()

    assert statuses == {
        "xai": "warmed",
        "gemini": "warmed",
        "glm": "warmed",
        "deepseek": "warmed",
        "qwen": "failed:FileNotFoundError",
        "openai": "disabled",
        "chatgpt": "disabled",
    }
    assert all(client.warmed for client in (xai, gemini, glm, deepseek))
    assert registry.resolve(provider=ProviderName.XAI).client is xai
    # Best-effort warmup must not hide misconfiguration on real resolution.
    with pytest.raises(FileNotFoundError):
        registry.resolve(provider=ProviderName.QWEN)
    await registry.close()


@pytest.mark.asyncio
async def test_registry_prewarm_propagates_cancellation() -> None:
    class _CancelledClient(_Client):
        async def prewarm_transport(self) -> None:
            raise asyncio.CancelledError

    registry = _registry(xai=_CancelledClient("xai"))

    with pytest.raises(asyncio.CancelledError):
        await registry.prewarm_transports()
    await registry.close()


@pytest.mark.parametrize(
    (
        "provider",
        "expected_model",
        "supports_non_streaming",
    ),
    (
        (ProviderName.XAI, "grok-test", True),
        (ProviderName.GEMINI, "gemini-test", False),
        (ProviderName.GLM, "glm-test", True),
        (ProviderName.DEEPSEEK, "deepseek-test", True),
        (ProviderName.QWEN, "qwen-test", True),
    ),
)
def test_registry_resolves_each_native_provider_adapter(
    provider: ProviderName,
    expected_model: str,
    supports_non_streaming: bool,
) -> None:
    clients = {
        ProviderName.XAI: _Client("xai"),
        ProviderName.GEMINI: _Client("gemini"),
        ProviderName.GLM: _Client("glm"),
        ProviderName.DEEPSEEK: _Client("deepseek"),
        ProviderName.QWEN: _Client("qwen"),
    }
    registry = _registry(
        xai=clients[ProviderName.XAI],
        gemini=clients[ProviderName.GEMINI],
        glm=clients[ProviderName.GLM],
        deepseek=clients[ProviderName.DEEPSEEK],
        qwen=clients[ProviderName.QWEN],
    )

    resolved = registry.resolve(provider=provider)

    assert resolved.name is provider
    assert resolved.model == expected_model
    assert resolved.client is clients[provider]
    assert resolved.capabilities.supports_request_metadata is False
    assert resolved.capabilities.supports_non_streaming is supports_non_streaming


def test_registry_injects_provider_generation_policy() -> None:
    registry = _registry()

    glm = registry.resolve(provider=ProviderName.GLM)
    deepseek = registry.resolve(provider=ProviderName.DEEPSEEK)
    qwen = registry.resolve(provider=ProviderName.QWEN)

    assert glm.generation_policy.fresh_chain_fallback_models == ("glm-fallback-test",)
    assert deepseek.generation_policy.thinking_output_token_floor == 32_768
    assert qwen.generation_policy.thinking_output_token_floor == 81_920


def test_registry_rejects_unknown_providers() -> None:
    registry = _registry(xai=_Client("xai", enabled=False))

    with pytest.raises(ValueError, match="Unsupported provider"):
        registry.resolve(provider="unsupported")


def test_registry_resolves_metadata_before_actor_credentials_are_bound() -> None:
    client = _Client("xai", enabled=False)
    resolved = _registry(xai=client).resolve(provider=ProviderName.XAI)

    assert resolved.client is client
    assert resolved.model == "grok-test"
    assert resolved.enabled is False


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", list(ProviderName))
async def test_resolved_client_rejects_missing_actor_credentials_before_transport(
    provider: ProviderName,
) -> None:
    from vestry.runtime.provider_credentials import provider_credentials_scope

    registry = ProviderRegistry()
    try:
        with provider_credentials_scope({}):
            resolved = registry.resolve(provider=provider)
            assert resolved.enabled is False
            message = {
                ProviderName.OPENAI: "api_key_not_configured",
                ProviderName.CHATGPT: "account_not_connected",
            }.get(provider, "not configured")
            with pytest.raises(RuntimeError, match=message):
                await resolved.client.create(model=resolved.model, input="Test.")
            assert resolved.client._http is None
    finally:
        await registry.close()


@pytest.mark.asyncio
async def test_shared_registry_executes_concurrent_actor_requests_with_their_own_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
    from vestry.runtime.provider_credentials import provider_credentials_scope

    client = DeepSeekResponsesClient(base_url="https://suggestions.invalid")
    registry = ProviderRegistry(deepseek_factory=lambda: client)
    observed = []

    async def stream(**kwargs):
        await asyncio.sleep(0)
        observed.append((kwargs["metadata"]["user_id"], kwargs["credential"].api_key))
        yield None

    monkeypatch.setattr(client, "_stream_turn", stream)
    with provider_credentials_scope({}):
        resolved = registry.resolve(provider=ProviderName.DEEPSEEK)
        assert resolved.enabled is False

        async def execute(actor):
            with provider_credentials_scope({"deepseek": f"test-key-{actor}"}):
                await asyncio.sleep(0)
                events = await resolved.client.create(
                    model=resolved.model,
                    input="Test.",
                    stream=True,
                    metadata={"user_id": actor},
                )
                async for _event in events:
                    pass

        await asyncio.gather(execute("alice"), execute("bob"))
        assert resolved.enabled is False
    assert sorted(observed) == [("alice", "test-key-alice"), ("bob", "test-key-bob")]
    assert client._http is None


def test_registry_uses_default_model_for_blank_override() -> None:
    resolved = _registry().resolve(
        provider=ProviderName.XAI,
        provider_model="   ",
    )

    assert resolved.model == "grok-test"


def test_registry_resolves_authoritative_model_context_metadata() -> None:
    resolved = _registry().resolve(
        provider=ProviderName.XAI,
        provider_model="grok-4.3-latest",
    )

    assert resolved.model_info is not None
    assert resolved.model_info.context_window == 1_000_000
    assert resolved.model_info.effective_context_window() == 950_000
    assert resolved.model_info.auto_compact_token_limit() == 900_000
    assert resolved.model_info.source_url == "https://docs.x.ai/developers/pricing"


def test_registry_does_not_guess_context_metadata_for_unknown_deployment() -> None:
    resolved = _registry().resolve(
        provider=ProviderName.QWEN,
        provider_model="private-qwen-deployment",
    )

    assert resolved.model_info is None


def test_registry_resolves_qwen36_native_context_metadata() -> None:
    resolved = _registry().resolve(
        provider=ProviderName.QWEN,
        provider_model="Qwen3.6-27B",
    )

    assert resolved.model_info is not None
    assert resolved.model_info.context_window == 262_144
    assert resolved.model_info.effective_context_window() == 249_036
    assert resolved.model_info.auto_compact_token_limit() == 235_929
    assert resolved.model_info.source_url.startswith(
        "https://huggingface.co/Qwen/Qwen3.6-27B"
    )


def test_registry_uses_explicit_private_qwen_context_window_override() -> None:
    registry = _registry(qwen_context_window_override=131_072)

    configured = registry.resolve(provider=ProviderName.QWEN)
    unrelated = registry.resolve(
        provider=ProviderName.QWEN,
        provider_model="another-private-deployment",
    )

    assert configured.model_info is not None
    assert configured.model_info.context_window == 131_072
    assert configured.model_info.source_url == (
        "configuration:QWEN_CONTEXT_WINDOW_OVERRIDE"
    )
    assert unrelated.model_info is None


@pytest.mark.parametrize("override", (8_191, 2_000_001))
def test_provider_defaults_rejects_qwen_context_window_outside_config_bounds(
    override: int,
) -> None:
    with pytest.raises(ValueError, match="between 8192 and 2000000"):
        _registry(qwen_context_window_override=override)


@pytest.mark.parametrize(
    "field",
    ("xai_model", "gemini_model", "glm_model", "deepseek_model", "qwen_model"),
)
def test_provider_defaults_reject_blank_models(field: str) -> None:
    values = {
        "xai_model": "grok-test",
        "gemini_model": "gemini-test",
        "glm_model": "glm-test",
        "deepseek_model": "deepseek-test",
        "qwen_model": "qwen-test",
    }
    values[field] = " \n\t"

    with pytest.raises(ValueError, match=field):
        ProviderDefaults(**values)


def test_registry_requires_or_uses_an_explicit_default_provider() -> None:
    without_default = _registry(default_provider=None)
    with_default = _registry(default_provider=ProviderName.GEMINI)

    with pytest.raises(ValueError, match="No default provider configured"):
        without_default.resolve(provider=None)

    resolved = with_default.resolve(provider=None)
    assert resolved.name is ProviderName.GEMINI
    assert resolved.client.label == "gemini"


def test_registry_rejects_an_unsupported_default_on_resolution() -> None:
    registry = _registry(default_provider="unsupported")

    with pytest.raises(ValueError, match="Unsupported provider 'unsupported'"):
        registry.resolve(provider=None)


@pytest.mark.parametrize(
    "options,configured,expected",
    [
        ({"thinking": False}, None, 8192),
        ({"reasoning_effort": "none"}, None, 8192),
        ({"thinking": True, "reasoning_effort": "high"}, None, 131_072),
        ({}, None, 131_072),
        ({"thinking": False}, 2048, 2048),
        ({"thinking": True}, 8192, 32_768),
    ],
)
def test_deepseek_output_allowance_matches_the_wire_mode(options, configured, expected):
    provider = _registry().resolve(provider="deepseek")
    assert provider.generation_policy.output_budget(configured, options) == expected
