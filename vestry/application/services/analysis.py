"""
Analysis Service.

Conversation/session history facade over a narrow history backend.
"""

from __future__ import annotations

import json
from typing import Any

from vestry.application.services.proposals import ProposalService
from vestry.application.services.session_history import (
    SessionHistoryBackend,
    SessionHistoryUnavailable,
    _artifact_payloads_for_history,
)
from vestry.application.services.session_read_state import SessionReadStateStore
from vestry.attribution.contracts import (
    AnswerDocument,
    AttributedAnswer,
    AttributionGraphSnapshot,
)
from vestry.attribution.history import read_persisted_attribution
from vestry.logging import get_logger

logger = get_logger(__name__)

_REMOVED_HISTORY_FIELDS = frozenset(
    {
        "facts",
        "formula_fact_ids",
        "formulas",
        "markdown",
        "markdown_compat",
        "parts",
        "references",
        "source_urls",
        "stream_version",
        "verified_claims",
    }
)


def _canonical_attributed_answer(
    item: dict[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    document_raw = item.get("document")
    attribution_raw = item.get("attribution")
    if (document_raw is None) != (attribution_raw is None):
        raise ValueError("history document and attribution must be present together")
    if document_raw is None:
        return None, None

    document = (
        document_raw
        if isinstance(document_raw, AnswerDocument)
        else AnswerDocument.model_validate_json(json.dumps(document_raw))
    )
    attribution = (
        attribution_raw
        if isinstance(attribution_raw, AttributionGraphSnapshot)
        else read_persisted_attribution(attribution_raw, document=document)
    )
    answer = AttributedAnswer(document=document, attribution=attribution)
    return (
        answer.document.model_dump(mode="json"),
        answer.attribution.model_dump(mode="json"),
    )


async def _hydrate_proposal_groups_from_store(
    groups: Any,
    proposal_service: ProposalService,
    *,
    actor: str | None,
) -> list[dict[str, Any]]:
    row = {"proposal_groups": groups}
    await _hydrate_proposal_rows([row], proposal_service, actor=actor)
    return row["proposal_groups"]


async def _hydrate_proposal_rows(
    rows: list[dict[str, Any]],
    proposal_service: ProposalService,
    *,
    actor: str | None,
) -> None:
    """Fetch each actor-owned group once across the complete history snapshot."""
    from vestry.application.services.proposal_models import (
        document_to_proposal_group_api,
    )

    group_ids = list(
        dict.fromkeys(
            group_id
            for row in rows
            for group in (
                row["proposal_groups"]
                if isinstance(row.get("proposal_groups"), list)
                else []
            )
            if isinstance(group, dict)
            and isinstance(group_id := group.get("group_id"), str)
            and group_id.strip()
        )
    )
    documents = (
        await proposal_service.get_group_documents(group_ids, actor=actor)
        if actor is not None and group_ids
        else {}
    )
    for row in rows:
        groups = row.get("proposal_groups")
        row["proposal_groups"] = [
            document_to_proposal_group_api(doc)
            if isinstance(raw.get("group_id"), str)
            and (doc := documents.get(raw["group_id"])) is not None
            else dict(raw)
            for raw in (groups if isinstance(groups, list) else [])
            if isinstance(raw, dict)
        ]


def _normalize_session_history_item(item: dict[str, Any]) -> dict[str, Any]:
    """Return the typed answer/attribution history contract without fallbacks."""

    removed_fields = sorted(_REMOVED_HISTORY_FIELDS.intersection(item))
    if removed_fields:
        raise ValueError(
            "history row uses removed answer fields: " + ", ".join(removed_fields)
        )

    document, attribution = _canonical_attributed_answer(item)
    success = item.get("success")
    interaction_kind = item.get("interaction_kind") or "chat_turn"
    if success is not False and interaction_kind == "chat_turn" and document is None:
        raise ValueError("successful chat history requires document and attribution")

    proposal_groups: list[Any] = []
    meta = item.get("interaction_metadata")
    if isinstance(meta, dict):
        raw_pg = meta.get("proposal_groups")
        if isinstance(raw_pg, list):
            proposal_groups = raw_pg
    artifacts = _artifact_payloads_for_history(
        item.get("artifacts", []),
        document=document,
        attribution=attribution,
    )
    public_metadata = (
        {key: value for key, value in meta.items() if key != "artifacts"}
        if isinstance(meta, dict)
        else meta
    )
    normalized = {
        "id": item.get("id"),
        "query": item.get("query"),
        "response_summary": item.get("response_summary"),
        "tools_used": item.get("tools_used") or [],
        "output_schema": item.get("output_schema"),
        "artifacts": artifacts,
        "thinking_steps": item.get("thinking_steps"),
        "thinking_start_ms": item.get("thinking_start_ms"),
        "reasoning_text": item.get("reasoning_text"),
        "document": document,
        "attribution": attribution,
        "posthoc_verification": item.get("posthoc_verification"),
        "interaction_kind": interaction_kind,
        "interaction_metadata": public_metadata,
        "proposal_groups": proposal_groups,
        "tool_permissions": item.get("tool_permissions") or [],
        "success": success is not False,
        "feedback_vote": item.get("feedback_vote"),
        "created_at": item.get("created_at"),
    }
    return normalized


class AnalysisService:
    """
    Service for session-oriented chat history reads.

    Design Note:
    - This service depends on a narrow session-history backend
    - Production reads/writes no longer route through the legacy pipeline
    - Concrete implementation is injected via constructor for easy testing
    """

    def __init__(
        self,
        history_service: SessionHistoryBackend,
        proposal_service: object | None = None,
        session_read_store: SessionReadStateStore | None = None,
    ) -> None:
        """
        Initialize with injected dependencies.

        Args:
            history_service: Backend for session/history reads and writes.
            proposal_service: Ledger proposal lifecycle owner used to hydrate
                approval cards on read.
            session_read_store: Optional durable read-cursor store.
        """
        self._history = history_service
        self._proposal_service = proposal_service
        self._session_read_store = session_read_store

    async def get_sessions(
        self, limit: int = 100, *, user_id: str | None = None
    ) -> list[str]:
        """
        Get list of active session IDs.

        Args:
            limit: Maximum number of sessions to return.

        Returns:
            List of session IDs.
        """
        return await self._history.get_sessions(limit=limit, user_id=user_id)

    async def get_session_summaries(
        self,
        limit: int = 100,
        *,
        user_id: str | None = None,
        archived: bool = False,
    ) -> list[dict[str, Any]]:
        """Get chat history rows from a single backend-owned summary contract."""
        raw_rows = await self._history.get_session_summaries(
            limit=limit,
            user_id=user_id,
            archived=archived,
        )

        rows = [dict(row) for row in raw_rows]
        if user_id and self._session_read_store is None:
            raise SessionHistoryUnavailable("session read state unavailable")
        for row in rows:
            row["needs_input"] = bool(row.get("needs_input", False))
            row["is_unread"] = False

        session_ids = [str(row.get("session_id") or "") for row in rows]
        if self._session_read_store is not None and user_id:
            read_states = await self._session_read_store.get_states(
                session_ids,
                user_id=user_id,
            )
            for row in rows:
                state = read_states.get(str(row.get("session_id") or ""))
                if state is not None:
                    row["is_unread"] = state.is_unread

        if not user_id:
            return rows
        if self._proposal_service is None:
            raise SessionHistoryUnavailable("session proposal state unavailable")
        pending_session_ids = await self._proposal_service.get_pending_session_ids(
            session_ids,
            actor=user_id,
        )
        for row in rows:
            if row.get("session_id") in pending_session_ids:
                row["needs_input"] = True
        return rows

    async def get_session_history(
        self,
        session_id: str,
        limit: int = 50,
        *,
        user_id: str | None = None,
        preview: bool = False,
        document_id: str | None = None,
    ) -> list[dict]:
        """
        Get conversation history for a specific session.

        Args:
            session_id: The session identifier.
            limit: Maximum number of interactions to return.

        Returns:
            Interactions with their canonical answer, ordered by time.
        """
        if preview:
            return await self._history.get_session_preview(session_id, user_id=user_id)
        raw = await self._history.get_session_history(
            session_id=session_id,
            limit=limit,
            **({"document_id": document_id} if document_id is not None else {}),
            user_id=user_id,
        )
        return await self._hydrate_history_rows(raw, user_id=user_id)

    async def get_turn_sidecars(
        self,
        turn_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> list[dict]:
        """Get mutable answer sidecars for an exact ordered Turn snapshot."""

        rows = await self._history.get_turn_sidecars(turn_ids, user_id=user_id)
        await _hydrate_proposal_rows(rows, self._proposal_service, actor=user_id)
        return rows

    async def _hydrate_history_rows(
        self,
        raw: list[dict[str, Any]],
        *,
        user_id: str | None,
    ) -> list[dict]:
        rows = [_normalize_session_history_item(dict(row)) for row in raw]
        await _hydrate_proposal_rows(rows, self._proposal_service, actor=user_id)
        return rows

    async def delete_session(
        self, session_id: str, *, user_id: str | None = None
    ) -> int:
        """Delete session data in RAG memory."""
        return await self._history.delete_session(session_id, user_id=user_id)

    async def session_exists(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> bool:
        """Return whether the exact user owns the canonical session row."""

        return await self._history.session_exists(session_id, user_id=user_id)

    async def set_session_title(
        self,
        session_id: str,
        title: str,
        *,
        user_id: str | None = None,
    ) -> None:
        await self._history.set_session_title(session_id, title, user_id=user_id)

    async def update_session_organization(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
        is_pinned: bool | None = None,
        is_archived: bool | None = None,
    ) -> dict[str, Any] | None:
        return await self._history.update_session_organization(
            session_id,
            user_id=user_id,
            is_pinned=is_pinned,
            is_archived=is_archived,
        )

    async def get_session_title_lookup(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> tuple[dict[str, str], dict[str, dict[str, str | None]]]:
        return await self._history.get_session_title_lookup(
            session_ids,
            user_id=user_id,
        )
