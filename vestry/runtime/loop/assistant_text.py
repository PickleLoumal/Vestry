"""Incremental model-text projection; canonical answer validation stays at completion.

Like Codex's AssistantTextStreamParser, consumed visible text is not parsed again.
Only an unfinished JSON escape or citation/control delimiter remains pending.
"""

from __future__ import annotations

import json
import re
import unicodedata

# Some providers return literal layout whitespace in the final answer string.
# It has the same Markdown meaning as its JSON escape. Other raw controls are invalid.
_NON_LAYOUT_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def decode_answer_json(raw: str) -> object:
    invalid = _NON_LAYOUT_CONTROL.search(raw)
    if invalid:
        raise json.JSONDecodeError("Invalid control character", raw, invalid.start())
    return json.loads(raw, strict=False)

CONTROL_PREFIXES = (
    "<|dsml|",
    "<||dsml||",
    "</|dsml|",
    "</||dsml||",
    "<original_code_end>",
    "<commit_begin>",
)


class MarkdownFieldDecoder:
    """Read the top-level markdown string without reparsing growing JSON prefixes."""

    def __init__(self) -> None:
        self.depth = 0
        self.in_string = False
        self.string_kind = "ignore"
        self.key = ""
        self.key_parts: list[str] = []
        self.expect_key = False
        self.expect_value = False
        self.escape = False
        self.unicode_digits: str | None = None
        self.high_surrogate: int | None = None
        self.invalid = False

    def push(self, text: str) -> str:
        out: list[str] = []

        def decoded(value: str) -> None:
            if self.string_kind == "key":
                self.key_parts.append(value)
            elif self.string_kind == "markdown":
                out.append(value)

        for char in text:
            if self.invalid:
                break
            if self.in_string:
                if self.unicode_digits is not None:
                    self.unicode_digits += char
                    if len(self.unicode_digits) == 4:
                        try:
                            codepoint = int(self.unicode_digits, 16)
                        except ValueError:
                            self.invalid = True
                            break
                        self.unicode_digits = None
                        if self.high_surrogate is not None:
                            if not 0xDC00 <= codepoint <= 0xDFFF:
                                self.invalid = True
                                break
                            decoded(
                                chr(
                                    0x10000
                                    + ((self.high_surrogate - 0xD800) << 10)
                                    + codepoint
                                    - 0xDC00
                                )
                            )
                            self.high_surrogate = None
                        elif 0xD800 <= codepoint <= 0xDBFF:
                            self.high_surrogate = codepoint
                        elif 0xDC00 <= codepoint <= 0xDFFF:
                            self.invalid = True
                        else:
                            decoded(chr(codepoint))
                    continue
                if self.escape:
                    self.escape = False
                    if char == "u":
                        self.unicode_digits = ""
                    elif char in '"\\/bfnrt' and self.high_surrogate is None:
                        decoded(
                            {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}.get(
                                char, char
                            )
                        )
                    else:
                        self.invalid = True
                    continue
                if char == "\\":
                    self.escape = True
                elif char == '"':
                    self.in_string = False
                    if self.high_surrogate is not None:
                        self.invalid = True
                    if self.string_kind == "key":
                        self.key = "".join(self.key_parts)
                        self.key_parts.clear()
                        self.expect_key = False
                elif self.high_surrogate is not None or (
                    ord(char) < 32 and char not in "\t\r\n"
                ):
                    self.invalid = True
                else:
                    decoded(char)
                continue
            if char == '"':
                self.in_string = True
                self.string_kind = (
                    "key"
                    if self.depth == 1 and self.expect_key
                    else "markdown"
                    if self.depth == 1 and self.expect_value and self.key == "markdown"
                    else "ignore"
                )
                self.expect_value = False
            elif char in "{[":
                self.depth += 1
                if self.depth == 1:
                    self.expect_key = char == "{"
                self.expect_value = False
            elif char in "}]":
                self.depth -= 1
                self.expect_value = False
            elif self.depth == 1 and char == ":":
                self.expect_value = True
            elif self.depth == 1 and char == ",":
                self.expect_key = True
                self.expect_value = False
            elif not char.isspace():
                self.expect_value = False
        return "".join(out)


class CitationTextDecoder:
    opener = "<oai-mem-citation>"
    closer = "</oai-mem-citation>"

    def __init__(self) -> None:
        self.pending = ""
        self.hidden = False

    def push(self, text: str, *, final: bool = False) -> str:
        pending = self.pending + text
        visible: list[str] = []
        while pending:
            delimiter = self.closer if self.hidden else self.opener
            index = pending.find(delimiter)
            if index >= 0:
                if not self.hidden:
                    visible.append(pending[:index])
                    self.hidden = True
                else:
                    self.hidden = False
                pending = pending[index + len(delimiter) :]
                continue
            keep = 0
            if not final:
                for length in range(min(len(delimiter) - 1, len(pending)), 0, -1):
                    if pending.endswith(delimiter[:length]):
                        keep = length
                        break
            consumed = pending[:-keep] if keep else pending
            if not self.hidden:
                visible.append(consumed)
            pending = pending[-keep:] if keep else ""
            break
        self.pending = pending
        return "".join(visible)


class AssistantTextProjection:
    def __init__(self, *, structured: bool, control_integrity: bool) -> None:
        self.structured = structured
        self.control_integrity = control_integrity
        self.format: str | None = None if structured else "plain"
        self.leading: list[str] = []
        self.json = MarkdownFieldDecoder()
        self.citations = CitationTextDecoder()
        self.raw_parts: list[str] = []
        self.authored_parts: list[str] = []
        self.visible_parts: list[str] = []
        self._raw: str | None = None
        self._authored: str | None = None
        self._visible: str | None = None
        self.control_tail = ""
        self.visible_pending = ""
        self.control_artifact = False
        self.has_visible_content = False

    def append(self, text: str, *, final: bool = False) -> str:
        self.raw_parts.append(text)
        self._raw = None
        if self.format is None:
            self.leading.append(text)
            first = text.lstrip()
            if not first:
                return ""
            text = "".join(self.leading)
            self.leading.clear()
            self.format = "json" if first.startswith("{") else "plain"
        authored = self.json.push(text) if self.format == "json" else text
        self.authored_parts.append(authored)
        self._authored = None
        if self.control_integrity:
            candidate = self.control_tail + authored
            normalized = unicodedata.normalize("NFKC", candidate).casefold()
            self.control_artifact |= any(
                marker in normalized for marker in CONTROL_PREFIXES
            )
            self.control_tail = candidate[-max(map(len, CONTROL_PREFIXES)) :]
        visible = self.visible_pending + self.citations.push(authored, final=final)
        self.visible_pending = ""
        if self.control_integrity and not final:
            for start in range(
                max(0, len(visible) - max(map(len, CONTROL_PREFIXES))), len(visible)
            ):
                suffix = unicodedata.normalize("NFKC", visible[start:]).casefold()
                if any(marker.startswith(suffix) for marker in CONTROL_PREFIXES):
                    self.visible_pending = visible[start:]
                    visible = visible[:start]
                    break
        if self.control_artifact:
            return ""
        self.visible_parts.append(visible)
        self.has_visible_content |= bool(visible.strip())
        self._visible = None
        return visible

    @property
    def raw_text(self) -> str:
        if self._raw is None:
            self._raw = "".join(self.raw_parts)
        return self._raw

    @property
    def authored_text(self) -> str:
        if self._authored is None:
            self._authored = "".join(self.authored_parts)
        return self._authored

    @property
    def text(self) -> str:
        if self.control_artifact:
            return ""
        if self._visible is None:
            self._visible = "".join(self.visible_parts)
        return self._visible
