"""Actor-scoped overrides for ModelSlot bindings."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from vestry.runtime.model_routing.catalog import (
    ModelSlot,
    ProviderId,
    get_option,
    get_slot_definition,
    model_allowed_for_slot,
)


@dataclass(frozen=True, slots=True)
class SlotOverride:
    provider: ProviderId
    model: str
    enabled: bool | None = None
    """None means “leave enable flag at settings/catalog default”."""

    mode: str | None = None
    """Optional Chat-composer mode id (e.g. ``glm-5.2-effort-high``) for UI."""


@dataclass(frozen=True, slots=True)
class UserModelPreferences:
    """Persisted actor overrides. Missing slots fall through to settings defaults."""

    overrides: dict[ModelSlot, SlotOverride] = field(default_factory=dict)
    version: int = 1

    def override_for(self, slot: ModelSlot) -> SlotOverride | None:
        return self.overrides.get(slot)

    def to_payload(self) -> dict[str, Any]:
        slots: dict[str, Any] = {}
        for slot, override in self.overrides.items():
            entry: dict[str, Any] = {
                "provider": override.provider,
                "model": override.model,
            }
            if override.enabled is not None:
                entry["enabled"] = override.enabled
            if override.mode:
                entry["mode"] = override.mode
            slots[slot.value] = entry
        return {"version": self.version, "slots": slots}

    @classmethod
    def from_payload(cls, payload: dict[str, Any] | None) -> UserModelPreferences:
        if not isinstance(payload, dict):
            return cls()
        raw_slots = payload.get("slots")
        if not isinstance(raw_slots, dict):
            return cls(version=_as_version(payload.get("version")))

        overrides: dict[ModelSlot, SlotOverride] = {}
        for raw_key, raw_value in raw_slots.items():
            try:
                slot = ModelSlot(str(raw_key))
            except ValueError:
                continue
            if not isinstance(raw_value, dict):
                continue
            provider = str(raw_value.get("provider") or "").strip().lower()
            model = str(raw_value.get("model") or "").strip()
            if (
                provider
                not in {
                    "xai",
                    "gemini",
                    "glm",
                    "deepseek",
                    "qwen",
                    "openai",
                    "chatgpt",
                    "typesafe",
                }
                or not model
            ):
                continue
            try:
                definition = get_slot_definition(slot)
            except KeyError:
                continue
            if not definition.user_configurable:
                continue
            # Retire saved provider choices while retaining the actor's enable flag.
            if provider in {"xai", "gemini", "glm", "qwen"}:
                from vestry.orchestrator.chat_model_modes import CHAT_MODEL_MODES

                if (
                    not any(
                        profile.provider.value == provider
                        and profile.provider_model == model
                        for profile in CHAT_MODEL_MODES
                    )
                    or definition.default_provider != "deepseek"
                ):
                    continue
                enabled_raw = raw_value.get("enabled")
                overrides[slot] = SlotOverride(
                    provider=definition.default_provider,
                    model=definition.default_model,
                    mode=definition.default_mode,
                    enabled=enabled_raw if isinstance(enabled_raw, bool) else None,
                )
                continue
            if provider == "deepseek" and model in {
                "deepseek-v4-flash",
                "deepseek-v4-flash-vision-exp",
            }:
                from vestry.orchestrator.chat_model_modes import (
                    resolve_chat_model_mode_strict,
                )

                raw_value = dict(raw_value)
                old_mode = raw_value.get("mode")
                if isinstance(old_mode, str) and old_mode.strip():
                    profile = resolve_chat_model_mode_strict(old_mode)
                    if (
                        profile.provider.value != provider
                        or profile.provider_model != model
                    ):
                        raise ValueError(
                            "Persisted model mode does not match its provider/model"
                        )
                    raw_value["mode"] = (
                        f"deepseek-flash-effort-{profile.reasoning_effort}"
                    )
                model = "deepseek-flash"
            if not model_allowed_for_slot(definition, provider, model):
                continue
            if get_option(provider, model) is None:
                continue
            enabled_raw = raw_value.get("enabled")
            enabled = enabled_raw if isinstance(enabled_raw, bool) else None
            mode_raw = raw_value.get("mode")
            mode = (
                mode_raw.strip()
                if isinstance(mode_raw, str) and mode_raw.strip()
                else None
            )
            if mode is not None:
                from vestry.orchestrator.chat_model_modes import (
                    resolve_chat_model_mode,
                )

                profile = resolve_chat_model_mode(mode)
                if (
                    profile.provider.value != provider
                    or profile.provider_model != model
                ):
                    raise ValueError(
                        "Persisted model mode does not match its provider/model"
                    )
                mode = profile.id
            overrides[slot] = SlotOverride(
                provider=provider,  # type: ignore[arg-type]
                model=model,
                enabled=enabled,
                mode=mode,
            )
        return cls(overrides=overrides, version=_as_version(payload.get("version")))


def _as_version(value: Any) -> int:
    if isinstance(value, int) and value > 0:
        return value
    return 1
