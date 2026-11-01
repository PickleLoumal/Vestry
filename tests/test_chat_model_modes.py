import pytest

from vestry.orchestrator.chat_model_modes import (
    chat_model_mode_ids,
    coerce_chat_model_mode_id,
    expand_automation_provider_options,
    normalize_automation_model_config,
    provider_options_for_chat_model_mode,
    resolve_chat_model_mode,
    resolve_chat_turn_model,
)
from vestry.runtime.providers.contracts import ProviderName


def test_resolve_glm_thinking_max_mode() -> None:
    mode = resolve_chat_model_mode("glm-thinking-max")
    assert mode.id == "glm-5.2-effort-max"
    assert mode.provider is ProviderName.GLM
    assert mode.provider_model == "glm-5.2"
    assert mode.thinking is True
    assert mode.reasoning_effort == "max"


def test_resolve_glm_52_canonical_effort() -> None:
    mode = resolve_chat_model_mode("glm-5.2-effort-medium")
    assert mode.id == "glm-5.2-effort-high"
    assert mode.provider_model == "glm-5.2"
    assert mode.thinking is True
    assert mode.reasoning_effort == "high"


def test_resolve_glm_51_modes() -> None:
    off = resolve_chat_model_mode("glm-5.1")
    assert off.provider_model == "glm-5.1"
    assert off.thinking is False
    assert off.reasoning_effort is None

    thinking = resolve_chat_model_mode("glm-5.1-thinking")
    assert thinking.provider_model == "glm-5.1"
    assert thinking.thinking is True
    assert thinking.reasoning_effort is None

    flash = resolve_chat_model_mode("glm-4.7-flash")
    assert flash.provider_model == "glm-4.7-flash"
    assert flash.thinking is False


def test_provider_options_for_glm_effort_levels() -> None:
    assert provider_options_for_chat_model_mode("glm") == {"thinking": False}
    assert provider_options_for_chat_model_mode("glm-thinking") == {
        "thinking": True,
        "reasoning_effort": "high",
    }
    assert provider_options_for_chat_model_mode("glm-thinking-max") == {
        "thinking": True,
        "reasoning_effort": "max",
    }
    assert provider_options_for_chat_model_mode("glm-5.2-effort-max") == {
        "thinking": True,
        "reasoning_effort": "max",
    }
    # GLM-5.1: thinking only — no reasoning_effort (unsupported by Z.AI).
    assert provider_options_for_chat_model_mode("glm-5.1") == {"thinking": False}
    assert provider_options_for_chat_model_mode("glm-5.1-thinking") == {
        "thinking": True
    }
    assert provider_options_for_chat_model_mode("glm-4.7-flash") == {"thinking": False}
    assert provider_options_for_chat_model_mode("reasoning") is None


def test_resolve_deepseek_v4_modes_and_provider_options() -> None:
    low_flash = resolve_chat_model_mode("deepseek-v4-flash-vision-exp-effort-low")
    assert low_flash.provider is ProviderName.DEEPSEEK
    assert low_flash.provider_model == "deepseek-v4-flash-vision-exp"
    assert low_flash.thinking is True
    assert provider_options_for_chat_model_mode(low_flash.id) == {
        "thinking": True,
        "reasoning_effort": "low",
    }

    low = resolve_chat_model_mode("deepseek-v4-pro-effort-low")
    assert low.provider_model == "deepseek-v4-pro"
    assert low.thinking is True
    assert provider_options_for_chat_model_mode(low.id) == {
        "thinking": True,
        "reasoning_effort": "low",
    }

    maximum = resolve_chat_model_mode("deepseek-v4-pro-effort-max")
    assert maximum.provider is ProviderName.DEEPSEEK
    assert maximum.provider_model == "deepseek-v4-pro"
    assert maximum.thinking is True
    assert provider_options_for_chat_model_mode(maximum.id) == {
        "thinking": True,
        "reasoning_effort": "max",
    }
    assert not any(
        mode_id.endswith(("-effort-medium", "-effort-xhigh"))
        for mode_id in chat_model_mode_ids()
        if mode_id.startswith("deepseek-v4-")
    )
    for legacy_effort in ("medium", "xhigh"):
        with pytest.raises(ValueError, match="Unsupported chat model/effort"):
            resolve_chat_turn_model("deepseek-v4-pro", legacy_effort)
    with pytest.raises(ValueError, match="Unsupported chat model mode"):
        resolve_chat_model_mode("deepseek-v4-flash-effort-low")


@pytest.mark.parametrize("effort", ("low", "high", "max"))
def test_deepseek_v41_native_model_keeps_selected_effort(effort: str) -> None:
    mode = resolve_chat_turn_model("deepseek-flash", effort)
    assert mode.provider is ProviderName.DEEPSEEK
    assert mode.provider_model == "deepseek-flash"
    assert provider_options_for_chat_model_mode(mode.id) == {
        "thinking": True,
        "reasoning_effort": effort,
    }


@pytest.mark.parametrize(
    "model", ["deepseek-flash", "deepseek-v4-pro", "deepseek-v4-flash-vision-exp"]
)
def test_deepseek_non_thinking_is_a_native_responses_mode(model):
    mode = resolve_chat_turn_model(model, "none")
    assert mode.reasoning_effort == "none"
    assert not mode.thinking
    assert provider_options_for_chat_model_mode(mode.id) == {"thinking": False}


def test_resolve_qwen_modes_and_official_sampling_options() -> None:
    direct = resolve_chat_model_mode("qwen3.6-27b")
    assert direct.provider is ProviderName.QWEN
    assert direct.provider_model == "Qwen3.6-27B"
    assert direct.thinking is False
    assert provider_options_for_chat_model_mode(direct.id) == {
        "thinking": False,
        "preserve_thinking": True,
        "temperature": 0.7,
        "top_p": 0.8,
        "top_k": 20,
        "min_p": 0.0,
        "presence_penalty": 1.5,
        "repetition_penalty": 1.0,
    }

    thinking = resolve_chat_model_mode("qwen3.6-27b-thinking")
    assert thinking.provider is ProviderName.QWEN
    assert thinking.thinking is True
    assert provider_options_for_chat_model_mode(thinking.id) == {
        "thinking": True,
        "preserve_thinking": True,
        "temperature": 1.0,
        "top_p": 0.95,
        "top_k": 20,
        "min_p": 0.0,
        "presence_penalty": 0.0,
        "repetition_penalty": 1.0,
    }


def test_expand_automation_options_from_mode() -> None:
    assert expand_automation_provider_options({"mode": "glm-5.2-effort-max"}) == {
        "mode": "glm-5.2-effort-max",
        "thinking": True,
        "reasoning_effort": "max",
    }
    assert expand_automation_provider_options({"mode": "glm-5.1-thinking"}) == {
        "mode": "glm-5.1-thinking",
        "thinking": True,
    }
    # The selected mode wins over stale duplicated options.
    assert expand_automation_provider_options(
        {"mode": "glm-5.2-effort-max", "thinking": False}
    ) == {
        "mode": "glm-5.2-effort-max",
        "thinking": True,
        "reasoning_effort": "max",
    }


def test_automation_model_config_keeps_deepseek_low_provider_specific() -> None:
    assert normalize_automation_model_config(
        {
            "provider": "deepseek",
            "model": "deepseek-v4-flash-vision-exp",
            "options": {
                "thinking": True,
                "reasoning_effort": "low",
                "temperature": 0.2,
            },
        }
    ) == {
        "provider": "deepseek",
        "model": "deepseek-v4-flash-vision-exp",
        "options": {
            "mode": "deepseek-v4-flash-vision-exp-effort-low",
            "temperature": 0.2,
        },
    }
    assert expand_automation_provider_options(
        {"mode": "deepseek-v4-flash-vision-exp-effort-low"},
        provider="deepseek",
        model="deepseek-v4-flash-vision-exp",
    ) == {
        "mode": "deepseek-v4-flash-vision-exp-effort-low",
        "thinking": True,
        "reasoning_effort": "low",
    }


def test_automation_write_normalizes_glm_effort_only_for_glm() -> None:
    assert normalize_automation_model_config(
        {
            "provider": "glm",
            "model": "glm-5.2",
            "options": {"thinking": True, "reasoning_effort": "low"},
        }
    ) == {
        "provider": "glm",
        "model": "glm-5.2",
        "options": {"mode": "glm-5.2-effort-high"},
    }


@pytest.mark.parametrize("model", ("glm-4.7-flash", "glm-4.7-flashx"))
def test_automation_write_uses_the_only_canonical_mode_for_direct_models(
    model: str,
) -> None:
    assert normalize_automation_model_config({"provider": "glm", "model": model}) == {
        "provider": "glm",
        "model": model,
        "options": {"mode": model},
    }


@pytest.mark.parametrize(
    "options",
    (
        {},
        {"mode": "deepseek-v4-flash-vision-exp-effort-medium"},
        {"mode": "not-a-mode"},
    ),
)
def test_automation_dispatch_rejects_missing_or_noncanonical_mode(
    options: dict[str, str],
) -> None:
    with pytest.raises(ValueError, match=r"canonical|missing"):
        expand_automation_provider_options(
            options,
            provider="deepseek",
            model="deepseek-v4-flash-vision-exp",
        )


def test_automation_dispatch_rejects_mode_provider_or_model_conflict() -> None:
    with pytest.raises(ValueError, match="provider conflicts"):
        expand_automation_provider_options(
            {"mode": "deepseek-v4-flash-vision-exp-effort-low"},
            provider="glm",
            model="deepseek-v4-flash-vision-exp",
        )
    with pytest.raises(ValueError, match="model conflicts"):
        expand_automation_provider_options(
            {"mode": "deepseek-v4-flash-vision-exp-effort-low"},
            provider="deepseek",
            model="deepseek-v4-pro",
        )


@pytest.mark.parametrize(
    ("config", "expected"),
    (
        (
            {"model": "gemini-3.5-flash"},
            {
                "provider": "gemini",
                "model": "gemini-3.5-flash",
                "options": {"mode": "gemini-thinking"},
            },
        ),
        (
            {"model": "deepseek-v4-flash-vision-exp"},
            {
                "provider": "deepseek",
                "model": "deepseek-v4-flash-vision-exp",
                "options": {"mode": "deepseek-v4-flash-vision-exp-effort-high"},
            },
        ),
        (
            {"provider": "xai"},
            {
                "provider": "xai",
                "model": "grok-4.3-latest",
                "options": {"mode": "reasoning"},
            },
        ),
    ),
)
def test_automation_write_canonicalizes_unique_partial_binding(
    config: dict[str, object],
    expected: dict[str, object],
) -> None:
    assert normalize_automation_model_config(config) == expected


@pytest.mark.parametrize("provider", ("deepseek", "glm"))
def test_automation_write_rejects_ambiguous_provider_only_binding(
    provider: str,
) -> None:
    with pytest.raises(ValueError, match="does not identify one model"):
        normalize_automation_model_config({"provider": provider})


def test_automation_write_rejects_nonobject_options() -> None:
    with pytest.raises(ValueError, match="must be an object"):
        normalize_automation_model_config({"options": []})


@pytest.mark.parametrize(
    "config",
    (
        {"provider": 123},
        {"model": 123},
        {"provider": 123, "options": {"mode": "gemini-thinking"}},
        {"model": ["gemini-3.5-flash"], "options": {"mode": "gemini-thinking"}},
    ),
)
def test_automation_write_rejects_malformed_binding_types(
    config: dict[str, object],
) -> None:
    with pytest.raises(ValueError, match=r"provider|model"):
        normalize_automation_model_config(config)


def test_unknown_mode_coerces_to_default() -> None:
    assert coerce_chat_model_mode_id("not-a-mode") == "deepseek-flash-effort-high"


def test_new_automation_uses_deepseek_without_legacy_provider_keys():
    config = normalize_automation_model_config({})
    assert config["provider"] == "deepseek"
    assert config["model"] == "deepseek-flash"
    assert config["options"]["mode"] == "deepseek-flash-effort-high"


@pytest.mark.parametrize("model", ["gpt-6-astra", "gpt-6-sol", "gpt-6-luna"])
def test_retired_gpt_models_cannot_be_selected_with_api_key(model):
    provider = "openai"
    from vestry.runtime.model_routing.catalog import get_option

    assert get_option(provider, model) is None
    with pytest.raises(ValueError, match="Unsupported chat model mode"):
        resolve_chat_model_mode(f"{provider}:{model}:effort:high")


@pytest.mark.parametrize("effort", ["low", "ultra", "default"])
def test_account_discovered_subscription_modes_survive_chat_and_automation(effort):
    from vestry.orchestrator.chat_model_modes import resolve_chat_model_mode_strict

    mode_id = f"chatgpt:account-model:effort:{effort}"
    profile = resolve_chat_model_mode_strict(mode_id)
    assert profile.provider is ProviderName.CHATGPT
    assert profile.provider_model == "account-model"
    assert (
        resolve_chat_turn_model("account-model", effort, provider="chatgpt") == profile
    )
    assert provider_options_for_chat_model_mode(mode_id) == (
        {} if effort == "default" else {"reasoning_effort": effort}
    )
    config = normalize_automation_model_config(
        {
            "provider": "chatgpt",
            "model": "account-model",
            "options": {"mode": mode_id},
        }
    )
    assert config["options"]["mode"] == mode_id
    assert config["provider"] == "chatgpt"
