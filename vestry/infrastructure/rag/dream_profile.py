"""Independent Dream financial profile block storage.

Dream's user-facing profile is intentionally separate from curated memory.
It is one current block per user plus an append-only revision history.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

import asyncpg

from vestry.infrastructure.rag.memory import MemoryService

DreamPatchAction = Literal["replace", "clear", "keep"]

DREAM_PROFILE_TITLE = "Dream financial profile"
DREAM_PROFILE_SECTION_DEFS: tuple[tuple[str, str], ...] = (
    ("cashflow_profile", "Cashflow Profile"),
    ("spending_pattern", "Spending Pattern"),
    ("risk_constraint_profile", "Risk/Constraint Profile"),
    ("goals_upcoming_events", "Goals & Upcoming Events"),
    ("evidence_boundary", "Evidence Boundary"),
)
DREAM_PROFILE_ALLOWED_KEYS = frozenset(
    key for key, _title in DREAM_PROFILE_SECTION_DEFS
)


class DreamProfileConflictError(RuntimeError):
    """Raised when a patch is based on a stale Dream profile revision."""


@dataclass(frozen=True, slots=True)
class DreamProfilePatch:
    key: str
    action: DreamPatchAction
    content: str | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class DreamProfileBlock:
    user_id: str
    title: str
    rendered_markdown: str
    sections: list[dict[str, Any]]
    id: UUID | None = None
    current_revision_id: UUID | None = None
    exists: bool = False
    source: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class DreamProfileRevision:
    id: UUID
    user_id: str
    source: str
    title: str
    sections_before: list[dict[str, Any]]
    sections_after: list[dict[str, Any]]
    rendered_before: str
    rendered_after: str
    patches: list[dict[str, Any]]
    evidence_payload: dict[str, Any] = field(default_factory=dict)
    model: str | None = None
    run_id: UUID | None = None
    created_at: datetime | None = None


def default_dream_profile_sections() -> list[dict[str, Any]]:
    return [
        {"key": key, "title": title, "content": "", "order": index}
        for index, (key, title) in enumerate(DREAM_PROFILE_SECTION_DEFS)
    ]


def render_dream_profile_markdown(sections: list[dict[str, Any]]) -> str:
    ordered = sorted(sections, key=lambda item: int(item.get("order", 0)))
    chunks: list[str] = []
    for section in ordered:
        title = str(section.get("title") or "").strip()
        content = str(section.get("content") or "").strip()
        if not title:
            continue
        chunks.append(f"## {title}\n{content}".rstrip())
    return "\n\n".join(chunks) + ("\n" if chunks else "")


def normalize_dream_profile_sections(raw: Any) -> list[dict[str, Any]]:
    parsed = raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None
    if not isinstance(parsed, list):
        parsed = []

    by_key: dict[str, dict[str, Any]] = {}
    for item in parsed:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "").strip()
        if key not in DREAM_PROFILE_ALLOWED_KEYS:
            continue
        by_key[key] = {
            "key": key,
            "title": str(item.get("title") or _title_for_key(key)),
            "content": str(item.get("content") or ""),
            "order": int(item.get("order", _order_for_key(key))),
        }

    sections = default_dream_profile_sections()
    for index, section in enumerate(sections):
        replacement = by_key.get(section["key"])
        if replacement is not None:
            replacement["order"] = index
            sections[index] = replacement
    return sections


def apply_dream_profile_patches(
    sections: list[dict[str, Any]],
    patches: list[DreamProfilePatch],
) -> list[dict[str, Any]]:
    next_sections = [
        dict(section) for section in normalize_dream_profile_sections(sections)
    ]
    by_key = {section["key"]: section for section in next_sections}

    for patch in patches:
        if patch.key not in DREAM_PROFILE_ALLOWED_KEYS:
            raise ValueError(f"unsupported Dream profile section key: {patch.key}")
        if patch.action not in {"replace", "clear", "keep"}:
            raise ValueError(f"unsupported Dream profile patch action: {patch.action}")
        section = by_key[patch.key]
        if patch.action == "replace":
            content = patch.content
            if content is None:
                raise ValueError("replace patch requires content")
            section["content"] = content.strip()
        elif patch.action == "clear":
            if not patch.reason or not patch.reason.strip():
                raise ValueError("clear patch requires reason")
            section["content"] = ""
        elif patch.action == "keep":
            continue

    return next_sections


class DreamProfileService:
    """Read and update the current user's independent Dream profile block."""

    def __init__(self, *, memory_service: MemoryService) -> None:
        self._memory = memory_service

    async def get_current(self, *, user_id: str) -> DreamProfileBlock:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT id, user_id, title, current_revision_id, sections,
                       rendered_markdown, source, created_at, updated_at
                FROM rag_dream_profile_blocks
                WHERE user_id = $1
                """,
                user_id,
            )
        if row is None:
            sections = default_dream_profile_sections()
            return DreamProfileBlock(
                user_id=user_id,
                title=DREAM_PROFILE_TITLE,
                sections=sections,
                rendered_markdown=render_dream_profile_markdown(sections),
                exists=False,
            )
        return self._row_to_block(row, exists=True)

    async def apply_user_patches(
        self,
        *,
        user_id: str,
        title: str,
        base_revision_id: UUID | None,
        patches: list[dict[str, Any] | DreamProfilePatch],
    ) -> DreamProfileBlock:
        normalized = [
            patch
            if isinstance(patch, DreamProfilePatch)
            else DreamProfilePatch(
                key=str(patch.get("key") or ""),
                action=str(patch.get("action") or "replace"),  # type: ignore[arg-type]
                content=patch.get("content"),
                reason=patch.get("reason"),
            )
            for patch in patches
        ]
        return await self.apply_patches(
            user_id=user_id,
            title=title,
            base_revision_id=base_revision_id,
            patches=normalized,
            source="user_edit",
            evidence_payload={},
            model=None,
            run_id=None,
        )

    async def apply_patches(
        self,
        *,
        user_id: str,
        title: str,
        base_revision_id: UUID | None,
        patches: list[DreamProfilePatch],
        source: str,
        evidence_payload: dict[str, Any],
        model: str | None = None,
        run_id: UUID | None = None,
        conn: asyncpg.Connection | None = None,
    ) -> DreamProfileBlock:
        if not title.strip():
            raise ValueError("Dream profile title is required")

        if conn is not None:
            return await self._apply_patches_on_conn(
                conn,
                user_id=user_id,
                title=title.strip(),
                base_revision_id=base_revision_id,
                patches=patches,
                source=source,
                evidence_payload=evidence_payload,
                model=model,
                run_id=run_id,
            )

        async with self._memory._connection() as fresh, fresh.transaction():
            return await self._apply_patches_on_conn(
                fresh,
                user_id=user_id,
                title=title.strip(),
                base_revision_id=base_revision_id,
                patches=patches,
                source=source,
                evidence_payload=evidence_payload,
                model=model,
                run_id=run_id,
            )

    async def _apply_patches_on_conn(
        self,
        conn: asyncpg.Connection,
        *,
        user_id: str,
        title: str,
        base_revision_id: UUID | None,
        patches: list[DreamProfilePatch],
        source: str,
        evidence_payload: dict[str, Any],
        model: str | None,
        run_id: UUID | None,
    ) -> DreamProfileBlock:
        row = await conn.fetchrow(
            """
            SELECT id, user_id, title, current_revision_id, sections,
                   rendered_markdown, source, created_at, updated_at
            FROM rag_dream_profile_blocks
            WHERE user_id = $1
            FOR UPDATE
            """,
            user_id,
        )
        if row is None:
            current = DreamProfileBlock(
                user_id=user_id,
                title=DREAM_PROFILE_TITLE,
                sections=default_dream_profile_sections(),
                rendered_markdown=render_dream_profile_markdown(
                    default_dream_profile_sections()
                ),
                exists=False,
            )
        else:
            current = self._row_to_block(row, exists=True)

        if current.current_revision_id != base_revision_id:
            raise DreamProfileConflictError("Dream profile revision is stale")

        next_sections = apply_dream_profile_patches(current.sections, patches)
        rendered = render_dream_profile_markdown(next_sections)
        if title == current.title.strip() and next_sections == current.sections:
            return current

        patch_payload = [
            {
                "key": patch.key,
                "action": patch.action,
                "content": patch.content,
                "reason": patch.reason,
            }
            for patch in patches
        ]
        revision_row = await conn.fetchrow(
            """
            INSERT INTO rag_dream_profile_revisions (
                user_id, source, title, base_revision_id,
                sections_before, sections_after,
                rendered_before, rendered_after,
                patches, evidence_payload, model, run_id
            )
            VALUES (
                $1, $2, $3, $4,
                $5::jsonb, $6::jsonb,
                $7, $8,
                $9::jsonb, $10::jsonb, $11, $12
            )
            RETURNING id
            """,
            user_id,
            source,
            title,
            base_revision_id,
            json.dumps(current.sections),
            json.dumps(next_sections),
            current.rendered_markdown,
            rendered,
            json.dumps(patch_payload),
            json.dumps(evidence_payload),
            model,
            run_id,
        )
        revision_id = revision_row["id"]
        block_row = await conn.fetchrow(
            """
            INSERT INTO rag_dream_profile_blocks (
                user_id, title, current_revision_id, sections,
                rendered_markdown, source, updated_at
            )
            VALUES ($1, $2, $3, $4::jsonb, $5, $6, NOW())
            ON CONFLICT (user_id) DO UPDATE SET
                title = EXCLUDED.title,
                current_revision_id = EXCLUDED.current_revision_id,
                sections = EXCLUDED.sections,
                rendered_markdown = EXCLUDED.rendered_markdown,
                source = EXCLUDED.source,
                updated_at = NOW()
            RETURNING id, user_id, title, current_revision_id, sections,
                      rendered_markdown, source, created_at, updated_at
            """,
            user_id,
            title,
            revision_id,
            json.dumps(next_sections),
            rendered,
            source,
        )
        return self._row_to_block(block_row, exists=True)

    @staticmethod
    def _row_to_block(row: Any, *, exists: bool) -> DreamProfileBlock:
        data = dict(row)
        sections = normalize_dream_profile_sections(
            MemoryService._parse_jsonb(data.get("sections"))
        )
        rendered = data.get("rendered_markdown") or render_dream_profile_markdown(
            sections
        )
        return DreamProfileBlock(
            id=data.get("id"),
            user_id=data["user_id"],
            title=data.get("title") or DREAM_PROFILE_TITLE,
            current_revision_id=data.get("current_revision_id"),
            sections=sections,
            rendered_markdown=rendered,
            source=data.get("source"),
            exists=exists,
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
        )


def _title_for_key(key: str) -> str:
    for candidate, title in DREAM_PROFILE_SECTION_DEFS:
        if candidate == key:
            return title
    return key


def _order_for_key(key: str) -> int:
    for index, (candidate, _title) in enumerate(DREAM_PROFILE_SECTION_DEFS):
        if candidate == key:
            return index
    return len(DREAM_PROFILE_SECTION_DEFS)


__all__ = [
    "DREAM_PROFILE_ALLOWED_KEYS",
    "DREAM_PROFILE_SECTION_DEFS",
    "DREAM_PROFILE_TITLE",
    "DreamProfileBlock",
    "DreamProfileConflictError",
    "DreamProfilePatch",
    "DreamProfileRevision",
    "DreamProfileService",
    "apply_dream_profile_patches",
    "default_dream_profile_sections",
    "normalize_dream_profile_sections",
    "render_dream_profile_markdown",
]
