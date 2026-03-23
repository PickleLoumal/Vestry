"""Compact strategist opcode parsing, validation, and translation helpers."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from vestry.presentation.schemas.streaming import NarrativeBlock, NarrativeDocument

BlockKey = Literal["p", "h", "b"]
BlockType = Literal["paragraph", "heading", "bullet_item"]
OpcodeName = Literal["open", "close", "txt", "fact"]
NarrativeEventName = Literal[
    "narrative_open",
    "narrative_text",
    "narrative_fact",
    "narrative_close",
]

_BLOCK_TYPE_MAP: dict[BlockKey, BlockType] = {
    "p": "paragraph",
    "h": "heading",
    "b": "bullet_item",
}
_KNOWN_KEYS = {"o", "k", "v", "id"}
_KEY_ALIASES = {
    "op": "o",
    "opcode": "o",
    "kind": "k",
    "value": "v",
    "text": "v",
    "fact_id": "id",
}


class OpcodeValidationError(ValueError):
    """Raised when a compact opcode line fails schema validation."""


class OpcodeProtocolError(ValueError):
    """Raised when otherwise valid opcodes violate stream state semantics."""


@dataclass(frozen=True)
class OpenOpcode:
    k: BlockKey
    o: Literal["open"] = "open"


@dataclass(frozen=True)
class CloseOpcode:
    o: Literal["close"] = "close"


@dataclass(frozen=True)
class TextOpcode:
    v: str
    o: Literal["txt"] = "txt"


@dataclass(frozen=True)
class FactOpcode:
    id: str
    o: Literal["fact"] = "fact"


NarrativeOpcode = OpenOpcode | CloseOpcode | TextOpcode | FactOpcode


@dataclass(frozen=True)
class TranslatedNarrativeEvent:
    name: NarrativeEventName
    payload: dict[str, str]


def _default_clock_ms() -> float:
    return time.monotonic() * 1000.0


def _repair_raw_opcode_dict(raw: object) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise OpcodeValidationError("opcode line must decode to a JSON object")

    repaired: dict[str, object] = {}
    for key, value in raw.items():
        normalized_key = _KEY_ALIASES.get(str(key), str(key))
        if normalized_key not in _KNOWN_KEYS:
            raise OpcodeValidationError(f"opcode contains unknown key {key!r}")
        if normalized_key in repaired:
            raise OpcodeValidationError(
                f"opcode contains duplicate normalized key {normalized_key!r}"
            )
        if isinstance(value, str) and normalized_key != "v":
            repaired[normalized_key] = value.strip()
        else:
            repaired[normalized_key] = value
    return repaired


def validate_opcode(raw: Mapping[str, object] | NarrativeOpcode) -> NarrativeOpcode:
    """Validate and normalize a compact opcode payload."""
    if isinstance(raw, (OpenOpcode, CloseOpcode, TextOpcode, FactOpcode)):
        payload: Mapping[str, object] = raw.__dict__
    else:
        payload = raw

    opcode = payload.get("o")
    if opcode == "open":
        if set(payload) != {"o", "k"}:
            raise OpcodeValidationError("open opcode requires only keys 'o' and 'k'")
        kind = payload.get("k")
        if kind not in _BLOCK_TYPE_MAP:
            raise OpcodeValidationError("open opcode 'k' must be one of p, h, or b")
        return OpenOpcode(k=kind)

    if opcode == "close":
        if set(payload) != {"o"}:
            raise OpcodeValidationError("close opcode requires only key 'o'")
        return CloseOpcode()

    if opcode == "txt":
        if set(payload) != {"o", "v"}:
            raise OpcodeValidationError("txt opcode requires only keys 'o' and 'v'")
        value = payload.get("v")
        if not isinstance(value, str):
            raise OpcodeValidationError("txt opcode 'v' must be a string")
        return TextOpcode(v=value)

    if opcode == "fact":
        if set(payload) != {"o", "id"}:
            raise OpcodeValidationError("fact opcode requires only keys 'o' and 'id'")
        fact_id = payload.get("id")
        if not isinstance(fact_id, str) or not fact_id:
            raise OpcodeValidationError("fact opcode 'id' must be a non-empty string")
        return FactOpcode(id=fact_id)

    if opcode in {"br", "bullet"}:
        raise OpcodeValidationError(f"unsupported v1 opcode {opcode!r}")

    raise OpcodeValidationError(f"unsupported opcode {opcode!r}")


def parse_opcode_line(line: str) -> NarrativeOpcode:
    """Parse one newline-delimited compact JSON opcode line."""
    stripped = line.strip()
    if not stripped:
        raise OpcodeValidationError("opcode line is empty")

    try:
        loaded = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise OpcodeValidationError(f"invalid opcode JSON: {exc.msg}") from exc

    return validate_opcode(_repair_raw_opcode_dict(loaded))


class OpcodeNarrativeTranslator:
    """Incrementally translate validated opcodes into SSE narrative events."""

    def __init__(
        self,
        *,
        fact_ids: Collection[str] | None = None,
        clock_ms: Callable[[], float] | None = None,
        text_coalesce_window_ms: int = 50,
    ) -> None:
        self._fact_ids = set(fact_ids) if fact_ids is not None else None
        self._clock_ms = clock_ms or _default_clock_ms
        self._text_coalesce_window_ms = text_coalesce_window_ms
        self._document = NarrativeDocument()
        self._current_block: NarrativeBlock | None = None
        self._pending_text = ""
        self._pending_text_block_id: str | None = None
        self._pending_text_started_ms: float | None = None
        self._block_seq = 0

    @property
    def document(self) -> NarrativeDocument:
        return self._document

    def push(self, opcode: NarrativeOpcode) -> list[TranslatedNarrativeEvent]:
        """Apply one opcode and return any emit-ready narrative events."""
        events: list[TranslatedNarrativeEvent] = []

        if isinstance(opcode, OpenOpcode):
            events.extend(self._flush_text())
            if self._current_block is not None:
                raise OpcodeProtocolError("received open while another block is still open")
            self._block_seq += 1
            block = NarrativeBlock(
                id=f"block_{self._block_seq:04d}",
                type=_BLOCK_TYPE_MAP[opcode.k],
                parts=[],
            )
            self._document.blocks.append(block)
            self._current_block = block
            events.append(
                TranslatedNarrativeEvent(
                    name="narrative_open",
                    payload={
                        "block_id": block.id,
                        "block_type": block.type,
                    },
                )
            )
            return events

        current = self._require_open_block()

        if isinstance(opcode, CloseOpcode):
            events.extend(self._flush_text())
            block_id = current.id
            self._current_block = None
            events.append(
                TranslatedNarrativeEvent(
                    name="narrative_close",
                    payload={"block_id": block_id},
                )
            )
            return events

        if isinstance(opcode, TextOpcode):
            now_ms = self._clock_ms()
            if (
                self._pending_text
                and self._pending_text_block_id == current.id
                and self._pending_text_started_ms is not None
                and now_ms - self._pending_text_started_ms <= self._text_coalesce_window_ms
            ):
                self._pending_text += opcode.v
                return events

            events.extend(self._flush_text())
            self._pending_text = opcode.v
            self._pending_text_block_id = current.id
            self._pending_text_started_ms = now_ms
            return events

        events.extend(self._flush_text())
        if self._fact_ids is not None and opcode.id not in self._fact_ids:
            raise OpcodeProtocolError(
                f"fact opcode references unknown fact_id {opcode.id!r}"
            )
        current.parts.append({"kind": "fact_ref", "fact_id": opcode.id})
        events.append(
            TranslatedNarrativeEvent(
                name="narrative_fact",
                payload={
                    "block_id": current.id,
                    "fact_id": opcode.id,
                },
            )
        )
        return events

    def flush(self) -> list[TranslatedNarrativeEvent]:
        """Flush any buffered text into a final narrative_text event."""
        events = self._flush_text()
        if self._current_block is not None:
            block_id = self._current_block.id
            self._current_block = None
            events.append(
                TranslatedNarrativeEvent(
                    name="narrative_close",
                    payload={"block_id": block_id},
                )
            )
        return events

    def _flush_text(self) -> list[TranslatedNarrativeEvent]:
        if not self._pending_text or self._pending_text_block_id is None:
            return []

        current = self._require_open_block(expected_id=self._pending_text_block_id)
        text = self._pending_text
        current.parts.append({"kind": "text", "text": text})

        event = TranslatedNarrativeEvent(
            name="narrative_text",
            payload={
                "block_id": self._pending_text_block_id,
                "text": text,
            },
        )
        self._pending_text = ""
        self._pending_text_block_id = None
        self._pending_text_started_ms = None
        return [event]

    def _require_open_block(self, expected_id: str | None = None) -> NarrativeBlock:
        if self._current_block is None:
            raise OpcodeProtocolError("opcode requires an open block")
        if expected_id is not None and self._current_block.id != expected_id:
            raise OpcodeProtocolError(
                "pending text block no longer matches the current open block"
            )
        return self._current_block


def normalize_to_document(opcodes: Iterable[NarrativeOpcode]) -> NarrativeDocument:
    """Normalize a sequence of validated opcodes into a `NarrativeDocument`."""
    translator = OpcodeNarrativeTranslator(fact_ids=None)
    for opcode in opcodes:
        translator.push(opcode)
    translator.flush()
    return translator.document
