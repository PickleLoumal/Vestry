"""Memory-backed session/history access for the Vestry Loop runtime."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Protocol

from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.attribution.history import read_persisted_attribution
from vestry.attribution.posthoc_verification import POSTHOC_ALGORITHM_VERSION
from vestry.logging import get_logger
from vestry.runtime.contracts import ArtifactPayload, RunOutput

if TYPE_CHECKING:
    from vestry.infrastructure.runtime_store import Interaction, RuntimeStore

logger = get_logger(__name__)


class SessionHistoryUnavailable(RuntimeError):
    """The durable chat/session store could not provide a trustworthy result."""


class SessionHistoryBackend(Protocol):
    async def get_sessions(
        self,
        limit: int = 100,
        *,
        user_id: str | None = None,
    ) -> list[str]: ...

    async def get_session_summaries(
        self,
        limit: int = 100,
        *,
        user_id: str | None = None,
        archived: bool = False,
    ) -> list[dict[str, Any]]: ...

    async def get_session_history(
        self,
        session_id: str,
        limit: int = 50,
        *,
        user_id: str | None = None,
        document_id: str | None = None,
    ) -> list[dict[str, Any]]: ...

    async def get_session_preview(
        self, session_id: str, *, user_id: str | None = None
    ) -> list[dict[str, Any]]: ...

    async def get_turn_sidecars(
        self,
        turn_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]: ...

    async def delete_session(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> int: ...

    async def session_exists(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> bool: ...

    async def set_session_title(
        self,
        session_id: str,
        title: str,
        *,
        user_id: str | None = None,
    ) -> None: ...

    async def update_session_organization(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
        is_pinned: bool | None = None,
        is_archived: bool | None = None,
    ) -> dict[str, Any] | None: ...

    async def get_session_title_lookup(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> tuple[dict[str, str], dict[str, dict[str, str | None]]]: ...


def _artifact_payloads_for_history(
    raw: object,
    *,
    document: object | None,
    attribution: object | None,
) -> list[dict[str, Any]]:
    """Validate the persisted artifact envelope before history publication."""

    if not isinstance(raw, (list, tuple)):
        raise TypeError("persisted artifacts must be a JSON array")
    artifacts = tuple(ArtifactPayload.model_validate(item) for item in raw)
    artifact_ids = [artifact.artifact_id for artifact in artifacts]
    if len(artifact_ids) != len(set(artifact_ids)):
        raise ValueError("persisted artifact ids must be unique")
    if (document is None) != (attribution is None):
        raise ValueError("history document and attribution must be present together")
    if document is None:
        if artifacts:
            raise ValueError("persisted artifacts require document and attribution")
        return []
    canonical_document = (
        document
        if isinstance(document, AnswerDocument)
        else AnswerDocument.model_validate_json(json.dumps(document))
    )
    canonical_attribution = (
        attribution
        if isinstance(attribution, AttributionGraphSnapshot)
        else read_persisted_attribution(attribution, document=canonical_document)
    )
    output = RunOutput(
        document=canonical_document,
        attribution=canonical_attribution,
        artifacts=artifacts,
    )
    return [artifact.model_dump(mode="json") for artifact in output.artifacts]


def _interaction_to_history_row(
    interaction: Interaction,
    *,
    posthoc_verification: Any | None = None,
) -> dict[str, Any]:
    metadata = interaction.interaction_metadata
    artifacts = _artifact_payloads_for_history(
        metadata.get("artifacts", []) if isinstance(metadata, Mapping) else [],
        document=interaction.document,
        attribution=interaction.attribution,
    )
    public_metadata = (
        {key: value for key, value in metadata.items() if key != "artifacts"}
        if isinstance(metadata, Mapping)
        else metadata
    )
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
        "interaction_metadata": public_metadata,
        "artifacts": artifacts,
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


class RuntimeSessionHistoryBackend:
    def __init__(self, runtime_store: RuntimeStore, memories=None) -> None:
        self._memory = runtime_store
        self._memories = memories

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

        try:
            return await self._memory.get_session_summaries(
                limit=limit,
                user_id=user_id,
                archived=archived,
            )
        except Exception as exc:
            logger.warning("session_summary_lookup_failed", error=str(exc))
            raise SessionHistoryUnavailable("session summaries unavailable") from exc

    async def get_session_preview(
        self, session_id: str, *, user_id: str | None = None
    ) -> list[dict[str, Any]]:
        try:
            return await self._memory.retrieve_session_preview(
                session_id, user_id=user_id
            )
        except Exception as exc:
            logger.warning(
                "session_preview_failed", session_id=session_id, error=str(exc)
            )
            raise SessionHistoryUnavailable("session preview unavailable") from exc

    async def get_session_history(
        self,
        session_id: str,
        limit: int = 50,
        *,
        user_id: str | None = None,
        document_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if self._memory is None:
            raise SessionHistoryUnavailable("memory service unavailable")

        try:
            interactions = await self._memory.retrieve_session_history(
                session_id=session_id,
                limit=limit,
                **({"document_id": document_id} if document_id is not None else {}),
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

    async def get_turn_sidecars(
        self,
        turn_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Read mutable sidecars for an exact canonical Turn snapshot."""

        if self._memory is None:
            raise SessionHistoryUnavailable("memory service unavailable")
        try:
            rows = await self._memory.retrieve_turn_sidecars(
                turn_ids,
                user_id=user_id,
            )
            # Visible turns can originate in several fork ancestors. Read the
            # exact authorized IDs together instead of one round trip per source.
            verifications = await self._memory.get_posthoc_verifications(
                session_id=None,
                interaction_ids=[row["id"] for row in rows],
                user_id=user_id,
                algorithm_version=POSTHOC_ALGORITHM_VERSION,
            )
            return [
                {
                    "id": row["id"],
                    "feedback_vote": row["feedback_vote"],
                    "proposal_groups": row["proposal_groups"],
                    "posthoc_verification": (
                        verification.model_dump(mode="json")
                        if (verification := verifications.get(row["id"])) is not None
                        else None
                    ),
                }
                for row in rows
            ]
        except Exception as exc:
            logger.warning("turn_sidecars_failed", error=str(exc))
            raise SessionHistoryUnavailable("turn sidecars unavailable") from exc

    async def _history_rows(
        self,
        interactions: list[Interaction],
        *,
        user_id: str | None,
    ) -> list[dict[str, Any]]:
        verifications: dict[str, Any] = {}
        by_session: dict[str, list[str]] = {}
        for interaction in interactions:
            by_session.setdefault(interaction.session_id, []).append(
                interaction.interaction_id
            )
        for source_session_id, interaction_ids in by_session.items():
            verifications.update(
                await self._memory.get_posthoc_verifications(
                    session_id=source_session_id,
                    interaction_ids=interaction_ids,
                    user_id=user_id,
                    algorithm_version=POSTHOC_ALGORITHM_VERSION,
                )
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
            raise SessionHistoryUnavailable("memory service unavailable")

        try:
            deleted = await self._memory.delete_session(session_id, user_id=user_id)
            if self._memories is not None and user_id:
                await self._memories.delete_thread(user_id, session_id)
            return deleted
        except Exception as exc:
            logger.warning(
                "session_delete_failed",
                error=str(exc),
                session_id=session_id,
            )
            raise SessionHistoryUnavailable("session deletion unavailable") from exc

    async def session_exists(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> bool:
        """Return whether the exact user owns the canonical session row."""

        if self._memory is None:
            raise SessionHistoryUnavailable("memory service unavailable")
        try:
            return await self._memory.session_exists(
                session_id,
                user_id=user_id,
            )
        except Exception as exc:
            logger.warning(
                "session_ownership_lookup_failed",
                error=str(exc),
                session_id=session_id,
            )
            raise SessionHistoryUnavailable("session ownership unavailable") from exc

    async def set_session_title(
        self,
        session_id: str,
        title: str,
        *,
        user_id: str | None = None,
    ) -> None:
        if self._memory is None:
            raise SessionHistoryUnavailable("memory service unavailable")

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
            raise SessionHistoryUnavailable("session title update unavailable") from exc

    async def update_session_organization(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
        is_pinned: bool | None = None,
        is_archived: bool | None = None,
    ) -> dict[str, Any] | None:
        if self._memory is None:
            raise SessionHistoryUnavailable("memory service unavailable")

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
            raise SessionHistoryUnavailable(
                "session organization update unavailable"
            ) from exc

    async def get_session_title_lookup(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> tuple[dict[str, str], dict[str, dict[str, str | None]]]:
        if self._memory is None:
            raise SessionHistoryUnavailable("memory service unavailable")

        try:
            return await self._memory.get_session_title_lookup_for_ids(
                session_ids,
                user_id=user_id,
            )
        except Exception as exc:
            logger.warning("session_title_lookup_failed", error=str(exc))
            raise SessionHistoryUnavailable("session title lookup unavailable") from exc
