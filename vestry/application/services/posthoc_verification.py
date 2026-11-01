"""Application module for deterministic verification of persisted answers."""

from __future__ import annotations

from typing import Protocol

from vestry.attribution.contracts import (
    AnswerDocument,
    AttributedAnswer,
    AttributionGraphSnapshot,
)
from vestry.attribution.posthoc_verification import (
    PostHocVerificationRecord,
    PostHocVerificationResult,
    required_tool_result_proof_refs,
    verify_answer_snapshot,
)
from vestry.attribution.source_snapshot import ToolResultProofRef, ToolResultSnapshot


class PostHocInteractionNotFound(LookupError):
    """The requested persisted interaction is not owned by the caller."""


class PostHocAnswerNotAttributed(RuntimeError):
    """The requested interaction has no canonical attributed answer."""


class AttributedInteraction(Protocol):
    document: AnswerDocument | None
    attribution: AttributionGraphSnapshot | None
    stored_attribution_hash: str | None


class PostHocVerificationStore(Protocol):
    async def get_interaction(
        self,
        *,
        session_id: str,
        interaction_id: str,
        user_id: str,
    ) -> AttributedInteraction: ...

    async def recover_completed_interaction_from_events(
        self,
        *,
        session_id: str,
        interaction_id: str,
        user_id: str,
    ) -> AttributedInteraction: ...

    async def get_tool_result_snapshots_for_proofs(
        self,
        *,
        session_id: str,
        proof_refs: tuple[ToolResultProofRef, ...],
        user_id: str,
    ) -> tuple[ToolResultSnapshot, ...]: ...

    async def save_posthoc_verification(
        self,
        result: PostHocVerificationResult,
        *,
        user_id: str,
    ) -> PostHocVerificationRecord: ...


class PostHocVerificationService:
    """Resolve an answer's generation-proof closure and verify it atomically."""

    def __init__(self, store: PostHocVerificationStore) -> None:
        self._store = store

    async def verify(
        self,
        *,
        session_id: str,
        interaction_id: str,
        user_id: str,
    ) -> PostHocVerificationRecord:
        try:
            interaction = await self._store.get_interaction(
                session_id=session_id,
                interaction_id=interaction_id,
                user_id=user_id,
            )
        except KeyError as exc:
            try:
                interaction = (
                    await self._store.recover_completed_interaction_from_events(
                        session_id=session_id,
                        interaction_id=interaction_id,
                        user_id=user_id,
                    )
                )
            except KeyError:
                raise PostHocInteractionNotFound(interaction_id) from exc

        if interaction.document is None or interaction.attribution is None:
            raise PostHocAnswerNotAttributed(interaction_id)

        answer = AttributedAnswer.from_validated_parts(
            document=interaction.document,
            attribution=interaction.attribution,
        )
        proof_refs = required_tool_result_proof_refs(answer.attribution)
        source_snapshots = await self._store.get_tool_result_snapshots_for_proofs(
            session_id=session_id,
            proof_refs=proof_refs,
            user_id=user_id,
        )
        result = verify_answer_snapshot(
            answer,
            interaction_id=interaction_id,
            source_snapshots=source_snapshots,
            stored_graph_hash=interaction.stored_attribution_hash,
        )
        try:
            return await self._store.save_posthoc_verification(
                result,
                user_id=user_id,
            )
        except KeyError as exc:
            raise PostHocInteractionNotFound(interaction_id) from exc


__all__ = [
    "PostHocAnswerNotAttributed",
    "PostHocInteractionNotFound",
    "PostHocVerificationService",
    "PostHocVerificationStore",
]
