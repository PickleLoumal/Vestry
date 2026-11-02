"""Cross-runtime canonical JSON for hashes and content-addressed payloads."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterator, Mapping
from functools import lru_cache
from json.encoder import encode_basestring


@lru_cache(maxsize=1024)
def _ordered_keys(keys: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    # Schema keys repeat across records. Cache their encoding/order only, never
    # mutable payloads or their hashes: every value still participates each time.
    return tuple(
        (key, encode_basestring(key))
        for key in sorted(keys, key=lambda key: key.encode("utf-16-be"))
    )


def _ecmascript_number(value: float) -> str:
    if not math.isfinite(value):
        raise ValueError("canonical JSON numbers must be finite")
    if value == 0:
        return "0"
    raw = repr(value).lower()
    if "e" not in raw:
        return raw.removesuffix(".0")
    mantissa, exponent_text = raw.split("e", 1)
    exponent = int(exponent_text)
    sign = ""
    if mantissa.startswith("-"):
        sign = "-"
        mantissa = mantissa[1:]
    digits = mantissa.replace(".", "").rstrip("0")
    if -6 <= exponent < 21:
        decimal_position = exponent + 1
        if decimal_position <= 0:
            return f"{sign}0.{('0' * -decimal_position)}{digits}"
        if decimal_position >= len(digits):
            return f"{sign}{digits}{('0' * (decimal_position - len(digits)))}"
        return f"{sign}{digits[:decimal_position]}.{digits[decimal_position:]}"
    fraction = f".{digits[1:]}" if len(digits) > 1 else ""
    exponent_sign = "+" if exponent >= 0 else ""
    return f"{sign}{digits[0]}{fraction}e{exponent_sign}{exponent}"


def canonical_json_string(value: object) -> str:
    """Return canonical JSON with UTF-16 key order and ECMAScript numbers."""

    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError(
                "canonical JSON strings must contain only Unicode scalar values"
            ) from exc
        return encode_basestring(value)
    if isinstance(value, int):
        try:
            binary64_value = float(value)
        except OverflowError as exc:
            raise ValueError(
                "canonical JSON integers must be exactly representable as binary64"
            ) from exc
        if not math.isfinite(binary64_value) or int(binary64_value) != value:
            raise ValueError(
                "canonical JSON integers must be exactly representable as binary64"
            )
        return _ecmascript_number(binary64_value)
    if isinstance(value, float):
        return _ecmascript_number(value)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonical_json_string(item) for item in value) + "]"
    if isinstance(value, Mapping):
        keys = tuple(value)
        if any(not isinstance(key, str) for key in keys):
            raise ValueError("canonical JSON objects must use string keys")
        try:
            ordered = _ordered_keys(keys)
        except UnicodeEncodeError as exc:
            raise ValueError(
                "canonical JSON keys must contain only Unicode scalar values"
            ) from exc
        return (
            "{"
            + ",".join(
                f"{encoded_key}:{canonical_json_string(value[key])}"
                for key, encoded_key in ordered
            )
            + "}"
        )
    raise TypeError(f"unsupported canonical JSON value: {type(value).__name__}")


def canonical_json_bytes(value: object) -> bytes:
    return canonical_json_string(value).encode("utf-8")


def canonical_json_hash(value: object) -> str:
    # The digest consumes exactly the same canonical bytes without retaining
    # the complete encoded graph alongside its model and JSON containers.
    digest = hashlib.sha256()
    chunks = []
    size = 0
    for chunk in _canonical_json_chunks(value):
        chunks.append(chunk)
        size += len(chunk)
        if size >= 65536:
            digest.update("".join(chunks).encode("utf-8"))
            chunks.clear()
            size = 0
    if chunks:
        digest.update("".join(chunks).encode("utf-8"))
    return digest.hexdigest()


def _canonical_json_chunks(value: object) -> Iterator[str]:
    if isinstance(value, (list, tuple)):
        yield "["
        for index, item in enumerate(value):
            if index:
                yield ","
            yield from _canonical_json_chunks(item)
        yield "]"
    elif isinstance(value, Mapping):
        keys = tuple(value)
        if any(not isinstance(key, str) for key in keys):
            raise ValueError("canonical JSON objects must use string keys")
        try:
            ordered = _ordered_keys(keys)
        except UnicodeEncodeError as exc:
            raise ValueError(
                "canonical JSON keys must contain only Unicode scalar values"
            ) from exc
        yield "{"
        for index, (key, encoded_key) in enumerate(ordered):
            if index:
                yield ","
            yield encoded_key
            yield ":"
            yield from _canonical_json_chunks(value[key])
        yield "}"
    else:
        yield canonical_json_string(value)


__all__ = ["canonical_json_bytes", "canonical_json_hash", "canonical_json_string"]
