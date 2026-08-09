"""Memory-backed session/history access for the Vestry Loop runtime."""

from __future__ import annotations

import inspect
from typing import TYPE_CHECKING, Any, Protocol

from vestry.attribution.posthoc_verification import POSTHOC_ALGORITHM_VERSION
from vestry.logging import get_logger

if TYPE_CHECKING:
    from vestry.infrastructure.rag import Interaction, MemoryService

logger = get_logger(__name__)


class SessionHistoryUnavailable(RuntimeError):
    """The durable chat/session store could not provide a trustworthy result."""


class SessionHistoryBackend(Protocol):
    async def get_sessions(
        self,
        limit: int = 100,
        *,
        user_id: str | None = None,
    ) -> list[str]:
        ...

    async def get_session_summaries(
        self,
        limit: int = 100,
        *,
        user_id: str | None = None,
        archived: bool = False,
    ) -> list[dict[str, Any]]:
        ...

    async def get_session_history(
        self,
        session_id: str,
        limit: int = 50,
        *,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        ...

    async def get_turn_history(
        self,
        turn_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        ...

    async def delete_session(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> int:
        ...

    async def set_session_title(
        self,
        session_id: str,
        title: str,
        *,
        user_id: str | None = None,
    ) -> None:
        ...

    async def update_session_organization(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
        is_pinned: bool | None = None,
        is_archived: bool | None = None,
    ) -> dict[str, Any] | None:
        ...

    async def get_session_titles(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> dict[str, str]:
        ...

    async def get_session_title_statuses(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> dict[str, dict[str, str | None]]:
        ...

    async def get_session_title_lookup(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> tuple[dict[str, str], dict[str, dict[str, str | None]]]:
        ...


def _interaction_to_history_row(
    interaction: Interaction,
    *,
    posthoc_verification: Any | None = None,
) -> dict[str, Any]:
    row = {
        "id": interaction.interaction_id,
        "query": interaction.query,
        "response_summary": interaction.response_summary,
        "tools_used": interaction.tools_used,
        "output_schema": interaction.output_schema,
        "thinking_steps": interaction.thinking_steps,
        "thinking_start_ms": interaction.thinking_start_ms,
        "reasoning_text": interaction.reasoning_text,
        "document": (
            interaction.document.model_dump(mode="json")
            if interaction.document is not None
            else None
        ),
        "attribution": (
            interaction.attribution.model_dump(mode="json")
            if interaction.attribution is not None
            else None
        ),
        "interaction_kind": interaction.interaction_kind,
        "interaction_metadata": interaction.interaction_metadata,
        "tool_permissions": interaction.tool_permissions,
        "success": interaction.success,
        "feedback_vote": interaction.feedback_vote,
        "created_at": interaction.created_at.isoformat(),
    }
    row["posthoc_verification"] = (
        posthoc_verification.model_dump(mode="json")
        if posthoc_verification is not None
        else None
    )
    return row


class MemorySessionHistoryBackend:
    def __init__(self, memory_service: MemoryService | None) -> None:
        self._memory = memory_service

    async def get_sessions(
        self,
        limit: int = 100,
        *,
        user_id: str | None = None,
    ) -> list[str]:
        if self._memory is None:
            raise SessionHistoryUnavailable("memory service unavailable")

        try:
            return await self._memory.get_session_ids(limit=limit, user_id=user_id)
        except Exception as exc:
            logger.warning("session_list_failed", error=str(exc))
            raise SessionHistoryUnavailable("session list unavailable") from exc

    async def get_session_summaries(
        self,
        limit: int = 100,
        *,
        user_id: str | None = None,
        archived: bool = False,
    ) -> list[dict[str, Any]]:
        if self._memory is None:
            raise SessionHistoryUnavailable("memory service unavailable")

        lookup = getattr(self._memory, "get_session_summaries", None)
        summary_lookup_failed = False
        if callable(lookup):
            try:
                return await lookup(limit=limit, user_id=user_id, archived=archived)
            except Exception as exc:
                summary_lookup_failed = True
                logger.warning(
                    "session_summary_lookup_failed",
                    error=str(exc),
                    fallback="legacy_session_list",
                )

        if archived:
            if summary_lookup_failed:
                raise SessionHistoryUnavailable(
                    "archived session summaries unavailable"
                )
            return []

        try:
            session_ids = await self.get_sessions(limit=limit, user_id=user_id)
            titles, statuses = await self.get_session_title_lookup(
                session_ids,
                user_id=user_id,
            )
            return [
                {
                    "session_id": session_id,
                    "title": titles.get(session_id),
                    "title_status": (statuses.get(session_id) or {}).get(
                        "title_status", "ready"
                    ),
                    "title_source": (statuses.get(session_id) or {}).get(
                        "title_source", "fallback"
                    ),
                    "title_error": (statuses.get(session_id) or {}).get("title_error"),
                    "title_updated_at": (statuses.get(session_id) or {}).get(
                        "title_updated_at"
                    ),
                    "last_activity_at": None,
                    "proposal_kinds": [],
                }
                for session_id in session_ids
            ]
        except Exception as exc:
            logger.warning("session_summary_lookup_failed", error=str(exc))
            if isinstance(exc, SessionHistoryUnavailable):
                raise
            raise SessionHistoryUnavailable("session summaries unavailable") from exc

    async def get_session_history(
        self,
        session_id: str,
        limit: int = 50,
        *,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if self._memory is None:
            raise SessionHistoryUnavailable("memory service unavailable")

        try:
            interactions = await self._memory.retrieve_session_history(
                session_id=session_id,
                limit=limit,
                user_id=user_id,
            )
            return await self._history_rows(
                list(reversed(interactions)),
                user_id=user_id,
            )
        except Exception as exc:
            logger.warning(
                "session_history_failed",
                error=str(exc),
                session_id=session_id,
            )
            raise SessionHistoryUnavailable("session history unavailable") from exc

    async def get_turn_history(
        self,
        turn_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Read mutable sidecars for an exact canonical Turn snapshot."""

        if self._memory is None:
            raise SessionHistoryUnavailable("memory service unavailable")
        try:
            interactions = await self._memory.retrieve_interactions(
                turn_ids,
                user_id=user_id,
            )
            return await self._history_rows(interactions, user_id=user_id)
        except Exception as exc:
            logger.warning("turn_history_failed", error=str(exc))
            raise SessionHistoryUnavailable("turn history unavailable") from exc

    async def _history_rows(
        self,
        interactions: list[Interaction],
        *,
        user_id: str | None,
    ) -> list[dict[str, Any]]:
        verifications: dict[str, Any] = {}
        verification_lookup = getattr(self._memory, "get_posthoc_verifications", None)
        if inspect.iscoroutinefunction(verification_lookup):
            by_session: dict[str, list[str]] = {}
            for interaction in interactions:
                by_session.setdefault(interaction.session_id, []).append(
                    interaction.interaction_id
                )
            for source_session_id, interaction_ids in by_session.items():
                try:
                    verifications.update(
                        await verification_lookup(
                            session_id=source_session_id,
                            interaction_ids=interaction_ids,
                            user_id=user_id,
                            algorithm_version=POSTHOC_ALGORITHM_VERSION,
                        )
                    )
                except Exception as exc:
                    logger.warning(
                        "session_posthoc_verification_hydration_failed",
                        error=str(exc),
                        session_id=source_session_id,
                    )
        return [
            _interaction_to_history_row(
                interaction,
                posthoc_verification=verifications.get(interaction.interaction_id),
            )
            for interaction in interactions
        ]

    async def delete_session(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> int:
        if self._memory is None:
            return 0

        try:
            return await self._memory.delete_session(session_id, user_id=user_id)
        except Exception as exc:
            logger.warning(
                "session_delete_failed",
                error=str(exc),
                session_id=session_id,
            )
            raise

    async def set_session_title(
        self,
        session_id: str,
        title: str,
        *,
        user_id: str | None = None,
    ) -> None:
        if self._memory is None:
            return

        try:
            await self._memory.upsert_session_title(
                session_id,
                title,
                user_id=user_id,
                title_status="ready",
                title_source="manual",
                title_error=None,
            )
        except Exception as exc:
            logger.warning(
                "session_title_failed",
                error=str(exc),
                session_id=session_id,
            )
            raise

    async def update_session_organization(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
        is_pinned: bool | None = None,
        is_archived: bool | None = None,
    ) -> dict[str, Any] | None:
        if self._memory is None:
            return None

        try:
            return await self._memory.update_session_organization(
                session_id,
                user_id=user_id,
                is_pinned=is_pinned,
                is_archived=is_archived,
            )
        except Exception as exc:
            logger.warning(
                "session_organization_update_failed",
                error=str(exc),
                session_id=session_id,
            )
            raise

    async def get_session_titles(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> dict[str, str]:
        if self._memory is None:
            return {}

        try:
            return await self._memory.get_session_titles_for_ids(
                session_ids,
                user_id=user_id,
            )
        except Exception as exc:
            logger.warning("session_titles_lookup_failed", error=str(exc))
            return {}

    async def get_session_title_statuses(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> dict[str, dict[str, str | None]]:
        if self._memory is None:
            return {}

        try:
            return await self._memory.get_session_title_statuses_for_ids(
                session_ids,
                user_id=user_id,
            )
        except Exception as exc:
            logger.warning("session_title_statuses_lookup_failed", error=str(exc))
            return {}

    async def get_session_title_lookup(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> tuple[dict[str, str], dict[str, dict[str, str | None]]]:
        if self._memory is None:
            return {}, {}

        try:
            lookup = getattr(self._memory, "get_session_title_lookup_for_ids", None)
            if callable(lookup):
                return await lookup(session_ids, user_id=user_id)
            titles = await self.get_session_titles(session_ids, user_id=user_id)
            statuses = await self.get_session_title_statuses(
                session_ids,
                user_id=user_id,
            )
            return titles, statuses
        except Exception as exc:
            logger.warning("session_title_lookup_failed", error=str(exc))
            return {}, {}
