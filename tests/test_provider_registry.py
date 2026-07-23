from __future__ import annotations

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
) -> ProviderRegistry:
    return ProviderRegistry(
        defaults=ProviderDefaults(
            default_provider=default_provider,
            xai_model="grok-test",
            gemini_model="gemini-test",
            glm_model="glm-test",
        ),
        xai_factory=lambda: xai or _Client("xai"),
        gemini_factory=lambda: gemini or _Client("gemini"),
        glm_factory=lambda: glm or _Client("glm"),
    )


@pytest.mark.asyncio
async def test_registry_prewarms_only_enabled_provider_transports() -> None:
    xai = _Client("xai")
    gemini = _Client("gemini", enabled=False)
    glm = _Client("glm")
    registry = _registry(xai=xai, gemini=gemini, glm=glm)

    statuses = await registry.prewarm_transports()

    assert statuses == {"xai": "warmed", "gemini": "disabled", "glm": "warmed"}
    assert xai.warmed is True
    assert gemini.warmed is False
    assert glm.warmed is True


@pytest.mark.parametrize(
    ("provider", "expected_model", "supports_non_streaming"),
    (
        (ProviderName.XAI, "grok-test", True),
        (ProviderName.GEMINI, "gemini-test", False),
        (ProviderName.GLM, "glm-test", True),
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
    }
    registry = _registry(
        xai=clients[ProviderName.XAI],
        gemini=clients[ProviderName.GEMINI],
        glm=clients[ProviderName.GLM],
    )

    resolved = registry.resolve(provider=provider)

    assert resolved.name is provider
    assert resolved.model == expected_model
    assert resolved.client is clients[provider]
    assert resolved.capabilities.supports_request_metadata is False
    assert resolved.capabilities.supports_non_streaming is supports_non_streaming


def test_registry_rejects_unknown_and_disabled_providers() -> None:
    registry = _registry(xai=_Client("xai", enabled=False))

    with pytest.raises(ValueError, match="Unsupported provider"):
        registry.resolve(provider="deepseek")
    with pytest.raises(RuntimeError, match="Provider 'xai' is disabled"):
        registry.resolve(provider=ProviderName.XAI)


def test_registry_uses_default_model_for_blank_override() -> None:
    resolved = _registry().resolve(
        provider=ProviderName.XAI,
        provider_model="   ",
    )

    assert resolved.model == "grok-test"


@pytest.mark.parametrize("field", ("xai_model", "gemini_model", "glm_model"))
def test_provider_defaults_reject_blank_models(field: str) -> None:
    values = {
        "xai_model": "grok-test",
        "gemini_model": "gemini-test",
        "glm_model": "glm-test",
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
    registry = _registry(default_provider="deepseek")

    with pytest.raises(ValueError, match="Unsupported provider 'deepseek'"):
        registry.resolve(provider=None)
