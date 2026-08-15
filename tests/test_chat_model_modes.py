from vestry.orchestrator.chat_model_modes import (
    coerce_chat_model_mode_id,
    expand_automation_provider_options,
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
    off = resolve_chat_model_mode("deepseek-v4-flash-effort-none")
    assert off.provider is ProviderName.DEEPSEEK
    assert off.provider_model == "deepseek-v4-flash"
    assert off.id == "deepseek-v4-flash-effort-low"
    assert off.thinking is True
    assert provider_options_for_chat_model_mode(off.id) == {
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
    assert resolve_chat_model_mode("deepseek-v4-pro-effort-xhigh").id == (
        "deepseek-v4-pro-effort-high"
    )
    assert resolve_chat_turn_model("deepseek-v4-pro", "medium").id == (
        "deepseek-v4-pro-effort-high"
    )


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
    assert expand_automation_provider_options({"mode": "glm-thinking-max"}) == {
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
        {"mode": "glm-thinking-max", "thinking": False}
    ) == {
        "mode": "glm-5.2-effort-max",
        "thinking": True,
        "reasoning_effort": "max",
    }


def test_unknown_mode_coerces_to_default() -> None:
    assert coerce_chat_model_mode_id("not-a-mode") == "glm-5.2-effort-high"
