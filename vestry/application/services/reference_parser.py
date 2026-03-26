from __future__ import annotations

import re

_REF_PATTERN = re.compile(r"\[ref:([A-Za-z0-9_:-]+)\]")


class ReferenceStreamParser:
    def __init__(self, *, known_fact_ids: set[str] | None = None) -> None:
        self._buffer = ""
        self._known_fact_ids = known_fact_ids

    def feed(self, text: str) -> list[dict[str, str]]:
        if text:
            self._buffer += text
        return self._drain(final=False)

    def finish(self) -> list[dict[str, str]]:
        return self._drain(final=True)

    def _drain(self, *, final: bool) -> list[dict[str, str]]:
        parts: list[dict[str, str]] = []

        while self._buffer:
            marker_start = self._buffer.find("[ref:")
            if marker_start == -1:
                text, remainder = self._split_safe_text(final=final)
                if text:
                    self._append_text(parts, text)
                self._buffer = remainder
                break

            if marker_start > 0:
                self._append_text(parts, self._buffer[:marker_start])
                self._buffer = self._buffer[marker_start:]

            marker_end = self._buffer.find("]")
            if marker_end == -1:
                if final:
                    self._append_text(parts, self._buffer)
                    self._buffer = ""
                break

            candidate = self._buffer[: marker_end + 1]
            match = _REF_PATTERN.fullmatch(candidate)
            if match is None:
                self._append_text(parts, candidate)
                self._buffer = self._buffer[marker_end + 1 :]
                continue

            fact_id = match.group(1)
            if self._known_fact_ids is not None and fact_id not in self._known_fact_ids:
                self._append_text(parts, candidate)
                self._buffer = self._buffer[marker_end + 1 :]
                continue

            parts.append({"type": "ref", "fact_id": fact_id})
            self._buffer = self._buffer[marker_end + 1 :]

        return parts

    def _split_safe_text(self, *, final: bool) -> tuple[str, str]:
        if final:
            return self._buffer, ""

        last_open_bracket = self._buffer.rfind("[")
        if last_open_bracket == -1:
            return self._buffer, ""

        suffix = self._buffer[last_open_bracket:]
        if "[ref:".startswith(suffix):
            return self._buffer[:last_open_bracket], suffix

        return self._buffer, ""

    @staticmethod
    def _append_text(parts: list[dict[str, str]], text: str) -> None:
        if not text:
            return
        if parts and parts[-1]["type"] == "text":
            parts[-1]["text"] += text
            return
        parts.append({"type": "text", "text": text})
