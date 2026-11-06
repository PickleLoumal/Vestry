"""Canonical helpers for immutable JSON snapshots."""

from __future__ import annotations

import math
from collections.abc import Mapping
from types import MappingProxyType

from pydantic import JsonValue

_IMMUTABLE_SCALARS = (str, int, float, bool, type(None))


def _normalize_json_branch(value: object) -> tuple[object, bool]:
    if isinstance(value, dict):
        normalized: dict[object, object] | None = None
        for key, item in value.items():
            normalized_item, changed = _normalize_json_branch(item)
            if not changed:
                continue
            if normalized is None:
                normalized = dict(value)
            normalized[key] = normalized_item
        return (normalized, True) if normalized is not None else (value, False)
    if isinstance(value, Mapping):
        return (
            {key: _normalize_json_branch(item)[0] for key, item in value.items()},
            True,
        )
    if isinstance(value, list):
        normalized_items: list[object] | None = None
        for index, item in enumerate(value):
            normalized_item, changed = _normalize_json_branch(item)
            if not changed:
                continue
            if normalized_items is None:
                normalized_items = list(value)
            normalized_items[index] = normalized_item
        return (
            (normalized_items, True) if normalized_items is not None else (value, False)
        )
    if isinstance(value, tuple):
        return ([_normalize_json_branch(item)[0] for item in value], True)
    return value, False


def normalize_json_input(value: object) -> object:
    """Return Pydantic-compatible containers, copying only changed branches."""
    return _normalize_json_branch(value)[0]


def copy_json_value(value: object) -> object:
    """Copy mutable or frozen JSON into one caller-owned mutable tree."""
    if isinstance(value, Mapping):
        return {key: copy_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [copy_json_value(item) for item in value]
    return value


def freeze_json_value(
    value: object,
) -> JsonValue | Mapping[str, JsonValue] | tuple[object, ...]:
    """Deep-freeze one JSON value and reject non-JSON input."""
    if isinstance(value, float) and not math.isfinite(value):
        raise TypeError(f"{value!r} is not a valid JSON number")
    if isinstance(value, _IMMUTABLE_SCALARS):
        return value
    if isinstance(value, Mapping):
        frozen_object: dict[str, JsonValue] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("JSON object keys must be strings")
            frozen_object[key] = freeze_json_value(item)  # type: ignore[assignment]
        return MappingProxyType(frozen_object)
    if isinstance(value, (list, tuple)):
        return tuple(freeze_json_value(item) for item in value)
    raise TypeError(f"{value!r} is not a valid JSON value")


def freeze_json_object(value: Mapping[str, object] | None) -> Mapping[str, JsonValue]:
    """Deep-freeze a JSON object."""
    if value is None:
        return MappingProxyType({})
    frozen = freeze_json_value(value)
    if not isinstance(frozen, Mapping):
        raise TypeError("Expected a JSON object mapping")
    return frozen


def thaw_json_value(value: object) -> JsonValue | dict[str, JsonValue] | list[object]:
    """Return mutable JSON containers from an immutable snapshot."""
    if isinstance(value, Mapping):
        return {
            key: thaw_json_value(item)  # type: ignore[dict-item]
            for key, item in value.items()
        }
    if isinstance(value, tuple):
        return [thaw_json_value(item) for item in value]
    return value  # type: ignore[return-value]


def thaw_json_object(value: Mapping[str, object]) -> dict[str, JsonValue]:
    """Return a mutable JSON object from an immutable snapshot."""
    thawed = thaw_json_value(value)
    if not isinstance(thawed, dict):
        raise TypeError("Expected a thawed JSON object")
    return thawed


__all__ = [
    "copy_json_value",
    "freeze_json_object",
    "freeze_json_value",
    "normalize_json_input",
    "thaw_json_object",
    "thaw_json_value",
]
