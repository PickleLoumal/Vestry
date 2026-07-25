"""Structured, revision-safe edits for the flexible Dream Markdown document."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

DreamOperationKind = Literal[
    "set_title",
    "replace_block",
    "insert_block_after",
    "remove_block",
]

_MAX_OPERATIONS = 50
_MAX_TITLE_CHARS = 200
_MAX_BLOCK_CHARS = 20_000
_MAX_DOCUMENT_CHARS = 100_000


class DreamDocumentOperationError(ValueError):
    """Raised when a structured Dream mutation cannot be applied safely."""


@dataclass(frozen=True, slots=True)
class DreamProfileDocumentBlock:
    block_id: str
    content_hash: str
    markdown: str

    def to_dict(self) -> dict[str, str]:
        return {
            "block_id": self.block_id,
            "content_hash": self.content_hash,
            "markdown": self.markdown,
        }


@dataclass(frozen=True, slots=True)
class DreamProfileOperation:
    op: DreamOperationKind
    block_id: str | None = None
    expected_content_hash: str | None = None
    after_block_id: str | None = None
    markdown: str | None = None
    title: str | None = None
    expected_title_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"op": self.op}
        for field in (
            "block_id",
            "expected_content_hash",
            "after_block_id",
            "markdown",
            "title",
            "expected_title_hash",
        ):
            value = getattr(self, field)
            if value is not None:
                payload[field] = value
        return payload


@dataclass(frozen=True, slots=True)
class DreamProfileDocumentChange:
    title: str
    content_markdown: str
    operations: tuple[DreamProfileOperation, ...]
    changed: bool
    evaluated_claims: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Segment:
    markdown: str
    separator_after: str
    block: DreamProfileDocumentBlock


@dataclass(frozen=True, slots=True)
class DreamProfileDocument:
    """A flexible Markdown document with snapshot-scoped structured mutations.

    Blocks are Markdown paragraphs separated by blank lines. Their IDs combine
    the content hash with an occurrence counter, so unchanged unique blocks keep
    the same identity even when another block is inserted before them. The
    document does not impose headings or a profile template.
    """

    title: str
    content_markdown: str
    _segments: tuple[_Segment, ...]

    @classmethod
    def from_markdown(
        cls, *, title: str, content_markdown: str
    ) -> DreamProfileDocument:
        normalized_title = title.strip()
        if not normalized_title:
            raise DreamDocumentOperationError("Dream profile title is required")
        normalized_content = content_markdown.replace("\r\n", "\n").strip("\n")
        raw_segments = _split_markdown(normalized_content)
        hash_occurrences: Counter[str] = Counter()
        segments: list[_Segment] = []
        for markdown, separator_after in raw_segments:
            content_hash = canonical_text_hash(markdown)
            occurrence = hash_occurrences[content_hash]
            hash_occurrences[content_hash] += 1
            block = DreamProfileDocumentBlock(
                block_id=f"block:{content_hash[:24]}:{occurrence}",
                content_hash=content_hash,
                markdown=markdown,
            )
            segments.append(
                _Segment(
                    markdown=markdown,
                    separator_after=separator_after,
                    block=block,
                )
            )
        return cls(
            title=normalized_title,
            content_markdown=normalized_content,
            _segments=tuple(segments),
        )

    @property
    def title_hash(self) -> str:
        return canonical_text_hash(self.title)

    @property
    def document_hash(self) -> str:
        return canonical_text_hash(self.content_markdown)

    @property
    def blocks(self) -> tuple[DreamProfileDocumentBlock, ...]:
        return tuple(segment.block for segment in self._segments)

    def apply(self, raw_operations: Any) -> DreamProfileDocumentChange:
        operations = normalize_dream_operations(raw_operations)
        by_id = {segment.block.block_id: segment for segment in self._segments}
        replacement_by_id: dict[str, str] = {}
        removed_ids: set[str] = set()
        inserts_by_anchor: defaultdict[str | None, list[str]] = defaultdict(list)
        next_title = self.title
        title_changed = False

        for operation in operations:
            if operation.op == "set_title":
                if operation.expected_title_hash != self.title_hash:
                    raise DreamDocumentOperationError(
                        "set_title expected_title_hash does not match the snapshot"
                    )
                next_title = operation.title or ""
                title_changed = next_title != self.title
                continue

            target_id = (
                operation.after_block_id
                if operation.op == "insert_block_after"
                else operation.block_id
            )
            if target_id is not None and target_id not in by_id:
                raise DreamDocumentOperationError(
                    f"operation references unknown block_id: {target_id}"
                )

            if operation.op in {"replace_block", "remove_block"}:
                assert operation.block_id is not None
                target = by_id[operation.block_id].block
                if operation.expected_content_hash != target.content_hash:
                    raise DreamDocumentOperationError(
                        f"content hash does not match block: {operation.block_id}"
                    )
                if operation.op == "replace_block":
                    replacement_by_id[operation.block_id] = operation.markdown or ""
                else:
                    removed_ids.add(operation.block_id)
                continue

            inserts_by_anchor[operation.after_block_id].append(operation.markdown or "")

        ambiguous_anchors = removed_ids.intersection(
            anchor for anchor in inserts_by_anchor if anchor is not None
        )
        if ambiguous_anchors:
            raise DreamDocumentOperationError(
                "cannot insert after a block removed by the same change set"
            )

        rendered: list[tuple[str, str]] = []
        for markdown in inserts_by_anchor.get(None, ()):
            rendered.append((markdown, "\n\n"))

        for segment in self._segments:
            block_id = segment.block.block_id
            if block_id in removed_ids:
                continue
            markdown = replacement_by_id.get(block_id, segment.markdown)
            anchored_inserts = inserts_by_anchor.get(block_id, ())
            if not anchored_inserts:
                rendered.append((markdown, segment.separator_after))
                continue
            rendered.append((markdown, "\n\n"))
            for index, inserted in enumerate(anchored_inserts):
                separator = (
                    segment.separator_after
                    if index == len(anchored_inserts) - 1
                    else "\n\n"
                )
                rendered.append((inserted, separator))

        next_content = "".join(
            markdown + separator for markdown, separator in rendered
        ).strip("\n")
        if len(next_content) > _MAX_DOCUMENT_CHARS:
            raise DreamDocumentOperationError(
                f"Dream profile must be at most {_MAX_DOCUMENT_CHARS} characters"
            )

        changed = title_changed or next_content != self.content_markdown
        evaluated_claims = tuple(
            _operation_claim(operation) for operation in operations
        )
        return DreamProfileDocumentChange(
            title=next_title,
            content_markdown=next_content,
            operations=operations,
            changed=changed,
            evaluated_claims=evaluated_claims,
        )


def normalize_dream_operations(
    raw_operations: Any,
) -> tuple[DreamProfileOperation, ...]:
    if not isinstance(raw_operations, Sequence) or isinstance(
        raw_operations, (str, bytes, bytearray)
    ):
        raise DreamDocumentOperationError("operations must be an array")
    if len(raw_operations) > _MAX_OPERATIONS:
        raise DreamDocumentOperationError(
            f"operations may contain at most {_MAX_OPERATIONS} items"
        )

    operations: list[DreamProfileOperation] = []
    mutated_blocks: set[str] = set()
    title_operations = 0
    allowed_fields = {
        "op",
        "block_id",
        "expected_content_hash",
        "after_block_id",
        "markdown",
        "title",
        "expected_title_hash",
    }
    for index, raw in enumerate(raw_operations):
        if not isinstance(raw, Mapping):
            raise DreamDocumentOperationError(f"operations[{index}] must be an object")
        unknown = set(raw).difference(allowed_fields)
        if unknown:
            unsupported = ", ".join(sorted(unknown))
            raise DreamDocumentOperationError(
                f"operations[{index}] has unsupported fields: {unsupported}"
            )
        op = str(raw.get("op") or "").strip()
        if op not in {
            "set_title",
            "replace_block",
            "insert_block_after",
            "remove_block",
        }:
            raise DreamDocumentOperationError(f"operations[{index}].op is invalid")
        fields_by_operation = {
            "set_title": {"op", "title", "expected_title_hash"},
            "replace_block": {
                "op",
                "block_id",
                "expected_content_hash",
                "markdown",
            },
            "insert_block_after": {"op", "after_block_id", "markdown"},
            "remove_block": {"op", "block_id", "expected_content_hash"},
        }
        populated_fields = {
            key for key, value in raw.items() if value is not None and value != ""
        }
        conflicting_fields = populated_fields.difference(fields_by_operation[op])
        if conflicting_fields:
            fields = ", ".join(sorted(conflicting_fields))
            raise DreamDocumentOperationError(
                f"operations[{index}] fields do not apply to {op}: {fields}"
            )

        block_id = _optional_string(raw.get("block_id"))
        expected_hash = _optional_string(raw.get("expected_content_hash"))
        after_block_id = _optional_string(raw.get("after_block_id"))
        expected_title_hash = _optional_string(raw.get("expected_title_hash"))
        markdown = _optional_markdown(raw.get("markdown"))
        title = _optional_string(raw.get("title"))

        if op == "set_title":
            title_operations += 1
            if title_operations > 1:
                raise DreamDocumentOperationError(
                    "only one set_title operation is allowed"
                )
            if not title or len(title) > _MAX_TITLE_CHARS:
                raise DreamDocumentOperationError(
                    f"set_title.title must be 1-{_MAX_TITLE_CHARS} characters"
                )
            if not expected_title_hash:
                raise DreamDocumentOperationError(
                    "set_title.expected_title_hash is required"
                )
        elif op in {"replace_block", "remove_block"}:
            if not block_id or not expected_hash:
                raise DreamDocumentOperationError(
                    f"{op} requires block_id and expected_content_hash"
                )
            if block_id in mutated_blocks:
                raise DreamDocumentOperationError(
                    f"block may be mutated only once: {block_id}"
                )
            mutated_blocks.add(block_id)
            if op == "replace_block" and markdown is None:
                raise DreamDocumentOperationError("replace_block.markdown is required")
        elif markdown is None:
            raise DreamDocumentOperationError("insert_block_after.markdown is required")

        operations.append(
            DreamProfileOperation(
                op=op,  # type: ignore[arg-type]
                block_id=block_id,
                expected_content_hash=expected_hash,
                after_block_id=after_block_id,
                markdown=markdown,
                title=title,
                expected_title_hash=expected_title_hash,
            )
        )
    return tuple(operations)


def canonical_text_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def canonical_json_hash(value: Any) -> str:
    encoded = json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _split_markdown(content: str) -> list[tuple[str, str]]:
    if not content:
        return []
    parts = re.split(r"(\n{2,})", content)
    return [
        (parts[index], parts[index + 1] if index + 1 < len(parts) else "")
        for index in range(0, len(parts), 2)
        if parts[index]
    ]


def _optional_string(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise DreamDocumentOperationError("operation string fields must be strings")
    normalized = value.strip()
    return normalized or None


def _optional_markdown(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise DreamDocumentOperationError("markdown must be a string")
    normalized = value.replace("\r\n", "\n").strip("\n")
    if not normalized.strip():
        raise DreamDocumentOperationError("markdown must not be blank")
    if len(normalized) > _MAX_BLOCK_CHARS:
        raise DreamDocumentOperationError(
            f"markdown blocks must be at most {_MAX_BLOCK_CHARS} characters"
        )
    return normalized


def _operation_claim(operation: DreamProfileOperation) -> str:
    target = operation.block_id or operation.after_block_id
    return f"{operation.op}:{target}" if target else operation.op


__all__ = [
    "DreamDocumentOperationError",
    "DreamProfileDocument",
    "DreamProfileDocumentBlock",
    "DreamProfileDocumentChange",
    "DreamProfileOperation",
    "canonical_json_hash",
    "canonical_text_hash",
    "normalize_dream_operations",
]
