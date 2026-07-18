from __future__ import annotations

import re
from collections.abc import Iterable

_REF_PATTERN = re.compile(
    r"(?<!\w)\[?\s*ref\s*[：:_\-]?\s*(?P<fact_id>[a-zA-Z]+[_\-]?\d+)\s*\]?",
    re.IGNORECASE,
)
_REF_START_PATTERN = re.compile(r"(?<!\w)\[?\s*ref\b", re.IGNORECASE)
_PENDING_BRACKETED_REF_PREFIX_PATTERN = re.compile(
    r"\[\s*(?:r(?:e(?:f)?)?)?$",
    re.IGNORECASE,
)
_COMPLETE_REF_PREFIX_PATTERN = re.compile(
    r"(?<!\w)(?P<bracket>\[)?\s*ref\s*[：:_\-]?\s*[a-zA-Z]+[_\-]?\d+\s*(?(bracket)\])",
    re.IGNORECASE,
)


def normalize_fact_id(value: str) -> str:
    """Canonical comparison key for fact ids (case/punctuation-insensitive)."""
    return re.sub(r"[^a-z0-9]", "", value.lower())


# Backwards-compatible private alias (internal callers/tests).
_normalize_fact_id = normalize_fact_id


class CitationNormalizer:
    def __init__(self, known_ids: Iterable[str]) -> None:
        self._canonical_ids: dict[str, str] = {}
        self._buffer = ""
        self.register_known_ids(known_ids)

    def register_known_ids(self, known_ids: Iterable[str]) -> None:
        for raw_id in known_ids:
            normalized = _normalize_fact_id(str(raw_id))
            if normalized:
                self._canonical_ids[normalized] = str(raw_id)

    def feed(self, chunk: str) -> str:
        if not chunk:
            return ""
        self._buffer += chunk
        flushable, tail = self._split_flushable(self._buffer)
        self._buffer = tail
        return self._replace_known_refs(flushable)

    def flush(self) -> str:
        remaining = self._buffer
        self._buffer = ""
        return self._replace_known_refs(remaining)

    def _split_flushable(self, buffer: str) -> tuple[str, str]:
        last_match = None
        for match in _REF_START_PATTERN.finditer(buffer):
            last_match = match

        if last_match is None:
            pending_bracket = _PENDING_BRACKETED_REF_PREFIX_PATTERN.search(buffer)
            if pending_bracket is not None:
                return buffer[: pending_bracket.start()], buffer[pending_bracket.start():]
            return buffer, ""

        suffix = buffer[last_match.start():]
        if _COMPLETE_REF_PREFIX_PATTERN.match(suffix):
            return buffer, ""

        return buffer[:last_match.start()], suffix

    def _replace_known_refs(self, text: str) -> str:
        if not text:
            return ""

        def _replace(match: re.Match[str]) -> str:
            fact_id = match.group("fact_id")
            canonical = self._canonical_ids.get(_normalize_fact_id(fact_id))
            if canonical is None:
                return match.group(0)
            return f"{{{{FACT:{canonical}}}}}"

        return _REF_PATTERN.sub(_replace, text)
