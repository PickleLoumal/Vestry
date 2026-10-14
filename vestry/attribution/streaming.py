"""Append-only presentation of an unverified evidence-authored model stream.

This lexer does not compile claims or grant evidence confidence. The untouched
model draft still goes through the canonical authoring/compiler/verifier path.
Only an ambiguous lexical suffix is delayed; already published prose is never
re-normalized when more model output arrives.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field

from vestry.attribution.anchors import (
    CITATION_LINK_RE,
    CITATION_MARKER_RE,
    MARKER_RE,
    VALUE_LINK_RE,
    value_anchor,
)
from vestry.attribution.authoring import (
    EvidenceAuthoringResolver,
    _looks_like_product_version,
)

_MEMORY_OPEN = "<oai-mem-citation>"
_MEMORY_CLOSE = "</oai-mem-citation>"
_MARKER_OPENERS = ("[value:", "[cite:", "[citation:")
_WORD = re.compile(r"[A-Za-z0-9_]")
_URI_PREFIXES = (
    "https://",
    "http://",
    "file://",
    "ftp://",
    "ftps://",
    "mailto:",
    "www.",
)
_URI_END = re.compile(r"[\s<>\"'`\u3002\uff0c\uff01\uff1f\uff1b]")


@dataclass(slots=True)
class _IdentityNode:
    children: dict[str, _IdentityNode] = field(default_factory=dict)
    identity: tuple[str, str] | None = None


class SafeEvidencePreviewStream:
    """Project safe preview fragments without treating them as a final answer.

    ``feed`` returns only a new suffix, and ``finish`` releases ordinary text
    that cannot be classified until end of input. A resolver is frozen for one
    assistant message; create another stream after a tool changes its evidence.
    """

    MAX_PENDING = 4096

    def __init__(self, resolver: EvidenceAuthoringResolver) -> None:
        self.resolver = resolver
        self._pending = ""
        self._context = ""
        self._code_delimiter = ""
        self._memory = False
        self._discard_marker = False
        self._discard_destination = False
        self._ordinary_destination_depth = 0
        self._destination_escape = False
        self._opaque_uri = False
        self._finished = False
        metadata = resolver.internal_metadata
        identities: dict[str, tuple[str, str]] = {}
        for kind, names in (
            ("reference", resolver.references.evidence_by_reference),
            ("alias", metadata.aliases),
            ("tool", metadata.tool_names),
            ("call", metadata.call_ids),
            ("scope", metadata.scope_assignments),
        ):
            for name in names:
                identities[name.lower()] = (name, kind)
        self._identities = _IdentityNode()
        for lowered, identity in identities.items():
            node = self._identities
            for character in lowered:
                node = node.children.setdefault(character, _IdentityNode())
            node.identity = identity
        self._aliases = {handle.alias: handle for handle in resolver.snapshot.handles}
        self._special = re.compile(
            "[" + re.escape("[<`~(hfmw" + "".join(self._identities.children)) + "]",
            re.IGNORECASE,
        )

    @property
    def pending_characters(self) -> int:
        return len(self._pending)

    def feed(self, delta: str) -> str:
        if self._finished:
            raise RuntimeError("A finished preview stream cannot accept more text")
        parts: list[str] = []
        for start in range(0, len(delta), self.MAX_PENDING):
            self._pending += delta[start : start + self.MAX_PENDING]
            parts.append(self._drain(final=False))
        return "".join(parts)

    def finish(self) -> str:
        if self._finished:
            return ""
        self._finished = True
        return self._drain(final=True)

    def _remember(self, raw: str) -> None:
        self._context = (self._context + raw)[-96:]

    def _handle(self, reference: str):
        return self.resolver.handle_for_reference(reference) or self._aliases.get(
            reference
        )

    def _citation(self, references: str) -> str:
        if self._code_delimiter:
            return ""
        aliases = [
            handle.alias
            for reference in references.split(",")
            if (handle := self._handle(reference.strip())) is not None
        ]
        return f"[cite:{','.join(aliases)}]" if aliases else ""

    def _token(self, token: str) -> str:
        for pattern in (VALUE_LINK_RE, CITATION_LINK_RE):
            if match := pattern.fullmatch(token):
                # The label is model-authored and may be wrong. Never silently
                # replace its quantity with the selected evidence display.
                label = self._plain(match.group("label"))
                handle = self._handle(match.group("reference"))
                if handle is None or self._code_delimiter:
                    return label
                if pattern is VALUE_LINK_RE:
                    # label already contains Markdown escapes from the model.
                    return f"[{label}](value:{handle.alias})"
                return label + self._citation(match.group("reference"))
        match = MARKER_RE.fullmatch(token) or CITATION_MARKER_RE.fullmatch(token)
        if match:
            kind = (match.groupdict().get("kind") or "cite").lower()
            if kind in {"artifact", "proposal"}:
                return token
            if kind == "value":
                handle = self._handle(match.group("ids").strip())
                if handle is None:
                    return ""
                if self._code_delimiter:
                    return handle.display_value
                return value_anchor(handle.alias)
            return self._citation(match.group("ids"))
        label_end = self._bracket_end(token)
        if (
            label_end is not None
            and label_end > 0
            and token[label_end : label_end + 1] == "("
            and token.endswith(")")
        ):
            label = self._plain(token[1 : label_end - 1])
            destination = token[label_end:]
            if destination[1:].lower().startswith(("value:", "cite:")):
                return label
            # Ordinary source/file URLs are not authoring identities. Keep
            # destinations byte-for-byte (including v1-shaped path segments).
            return "[" + label + "]" + destination
        return self._plain(token)

    def _plain(self, text: str) -> str:
        """Sanitize text nested inside one complete lexical token."""
        nested = copy.copy(self)
        nested._pending = ""
        nested._context = self._context
        nested._code_delimiter = self._code_delimiter
        # Brackets in this complete ordinary token must not recurse forever.
        return nested._drain_text(text)

    def _drain_text(self, text: str) -> str:
        self._pending = text
        return self._drain(final=True, parse_brackets=False)

    def _identity(self, raw: str, final: bool) -> tuple[int, str] | None:
        if self._context and _WORD.fullmatch(self._context[-1]):
            return None
        node = self._identities
        selected: tuple[str, str, int] | None = None
        for offset, character in enumerate(raw):
            child = node.children.get(character.lower())
            if child is None:
                break
            node = child
            end = offset + 1
            if end == len(raw) and not final:
                return 0, ""
            if node.identity is not None and (
                end == len(raw) or not _WORD.fullmatch(raw[end])
            ):
                name, kind = node.identity
                selected = name, kind, end
        if selected is None:
            return None
        name, kind, end = selected
        if kind == "reference" and _looks_like_product_version(
            self._context + raw[:end], reference_start=len(self._context)
        ):
            return end, raw[:end]
        if kind in {"reference", "alias"}:
            return end, self._citation(name)
        if kind == "scope":
            return end, ""
        replacement = (
            "公式计算"
            if re.search(r"[\u3400-\u9fff]", self._context)
            else "the calculation"
        )
        return end, replacement

    def _bracket_end(self, raw: str) -> int | None:
        depth = 0
        escaped = False
        for index, character in enumerate(raw):
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == "[":
                depth += 1
            elif character == "]":
                depth -= 1
                if depth == 0:
                    return index + 1
            elif character == "\n":
                return -index - 1
        return None

    def _drain(self, *, final: bool, parse_brackets: bool = True) -> str:
        parts: list[str] = []
        raw = self._pending
        position = 0
        while position < len(raw):
            rest = raw[position:]
            if self._opaque_uri:
                boundary = _URI_END.search(rest)
                length = boundary.start() if boundary else len(rest)
                if length:
                    parts.append(rest[:length])
                    self._remember(rest[:length])
                    position += length
                if boundary is None:
                    continue
                self._opaque_uri = False
                if length:
                    continue
            if self._ordinary_destination_depth:
                consumed = 0
                for consumed, character in enumerate(rest, 1):  # noqa: B007
                    if self._destination_escape:
                        self._destination_escape = False
                    elif character == "\\":
                        self._destination_escape = True
                    elif character == "(":
                        self._ordinary_destination_depth += 1
                    elif character == ")":
                        self._ordinary_destination_depth -= 1
                    elif character == "\n":
                        self._ordinary_destination_depth = 0
                    if not self._ordinary_destination_depth:
                        break
                parts.append(rest[:consumed])
                self._remember(rest[:consumed])
                position += consumed
                continue
            if rest[0] == "(" and self._context.endswith("]"):
                suffix = rest[1:].lower()
                if not final and any(
                    scheme.startswith(suffix) for scheme in ("value:", "cite:")
                ):
                    break
                if not suffix.startswith(("value:", "cite:")):
                    parts.append("(")
                    self._remember("(")
                    position += 1
                    self._ordinary_destination_depth = 1
                    continue
            if self._memory:
                closing = rest.find(_MEMORY_CLOSE)
                if closing < 0:
                    # Only a possible split closing tag needs to survive.
                    keep = 0
                    if not final:
                        for size in range(1, min(len(rest), len(_MEMORY_CLOSE)) + 1):
                            if _MEMORY_CLOSE.startswith(rest[-size:]):
                                keep = size
                    position = len(raw) - keep
                    break
                position += closing + len(_MEMORY_CLOSE)
                self._memory = False
                continue
            if self._discard_marker or self._discard_destination:
                match = re.search(
                    r"[)\n]" if self._discard_destination else r"[\]\n]", rest
                )
                if match is None:
                    position = len(raw)
                    break
                position += match.end()
                if match.group() == "\n":
                    parts.append("\n")
                    self._remember("\n")
                self._discard_marker = False
                self._discard_destination = False
                continue
            if not self._context or not _WORD.fullmatch(self._context[-1]):
                prefix = rest[:8].lower()
                uri_scheme = next(
                    (scheme for scheme in _URI_PREFIXES if prefix.startswith(scheme)),
                    None,
                )
                if uri_scheme is not None:
                    # A URL is an opaque destination, including in an autolink,
                    # code span or raw text. Its path may legitimately contain
                    # vN, a private-tool-shaped filename, or an evidence alias.
                    parts.append(rest[: len(uri_scheme)])
                    self._remember(rest[: len(uri_scheme)])
                    position += len(uri_scheme)
                    self._opaque_uri = True
                    continue
                if not final and any(
                    scheme.startswith(prefix) for scheme in _URI_PREFIXES
                ):
                    break
            if rest.startswith(_MEMORY_OPEN):
                position += len(_MEMORY_OPEN)
                self._memory = True
                continue
            if rest[0] == "<" and _MEMORY_OPEN.startswith(rest) and not final:
                break
            if final and len(rest) >= 5 and _MEMORY_OPEN.startswith(rest):
                position = len(raw)
                break
            if rest[0] in "`~":
                delimiter = rest[0]
                size = len(rest) - len(rest.lstrip(delimiter))
                if size == len(rest) and size <= self.MAX_PENDING and not final:
                    break
                fence = rest[:size]
                slash_count = len(self._context) - len(self._context.rstrip("\\"))
                if slash_count % 2 == 0 and (
                    delimiter == "`"
                    or (size >= 3 and not self._context.rsplit("\n", 1)[-1].strip())
                ):
                    if not self._code_delimiter:
                        self._code_delimiter = fence
                    elif self._code_delimiter == fence:
                        self._code_delimiter = ""
                parts.append(fence)
                self._remember(fence)
                position += size
                continue
            internal = rest[0] == "[" and any(
                rest[: len(opener)].lower() == opener for opener in _MARKER_OPENERS
            )
            partial = rest[0] == "[" and any(
                opener.startswith(rest.lower()) for opener in _MARKER_OPENERS
            )
            escaped = (len(self._context) - len(self._context.rstrip("\\"))) % 2
            if (
                parse_brackets
                and rest[0] == "["
                and ((not self._code_delimiter and not escaped) or internal or partial)
            ):
                end = self._bracket_end(rest[: self.MAX_PENDING + 1])
                if end is None:
                    if internal and (len(rest) > self.MAX_PENDING or final):
                        self._discard_marker = True
                        continue
                    if partial and len(rest) >= 3 and final:
                        position = len(raw)
                        break
                    if not final and len(rest) <= self.MAX_PENDING:
                        break
                elif end < 0:
                    if internal:
                        position += -end - 1
                        continue
                else:
                    if end == len(rest) and not final:
                        break
                    if rest[end : end + 1] == "(":
                        close = rest.find(")", end + 1, self.MAX_PENDING + 1)
                        if close >= 0:
                            end = close + 1
                        elif not final and len(rest) <= self.MAX_PENDING:
                            break
                        elif rest[end + 1 :].lower().startswith(("value:", "cite:")):
                            # Malformed destinations never disclose identities;
                            # the authored label still belongs to the preview.
                            parts.append(self._plain(rest[1 : end - 1]))
                            position += end + 1
                            self._discard_destination = True
                            continue
                        elif len(rest) > self.MAX_PENDING:
                            # Stream a long ordinary URL in its own lexical
                            # context; vN-shaped path segments stay literal.
                            label = self._plain(rest[:end])
                            parts.append(label + "(")
                            self._remember(rest[: end + 1])
                            position += end + 1
                            self._ordinary_destination_depth = 1
                            continue
                    token = rest[:end]
                    parts.append(self._token(token))
                    self._remember(token)
                    position += end
                    continue
            identity = self._identity(rest, final)
            if identity is not None:
                consumed, output = identity
                if not consumed:
                    break
                parts.append(output)
                self._remember(rest[:consumed])
                position += consumed
                continue
            next_special = self._special.search(rest, 1)
            length = next_special.start() if next_special else len(rest)
            text = rest[:length]
            parts.append(text)
            self._remember(text)
            position += length
        self._pending = raw[position:]
        return "".join(parts)
