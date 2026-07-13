"""
Analysis Service.

Conversation/session history facade over a narrow history backend.
"""

from __future__ import annotations

from typing import Any

from vestry.application.services.session_history import SessionHistoryBackend
from vestry.application.services.session_read_state import SessionReadStateService
from vestry.logging import get_logger

_LEGACY_PLACEHOLDER_RUNWAY_TOOLS = {"quant_get_cashflow", "quant_get_balance"}
logger = get_logger(__name__)


def _normalize_parts_list(value: Any) -> list[dict[str, Any]] | None:
    if not isinstance(value, list):
        return None

    parts: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            continue

        if item.get("type") == "text" and isinstance(item.get("text"), str):
            text = item["text"]
            if parts and parts[-1].get("type") == "text":
                parts[-1]["text"] += text
            else:
                parts.append({"type": "text", "text": text})
            continue

        if item.get("type") == "ref" and isinstance(item.get("fact_id"), str):
            fact_id = item["fact_id"].strip()
            if fact_id:
                parts.append({"type": "ref", "fact_id": fact_id})

    return parts


def _legacy_document_to_parts(document: Any) -> list[dict[str, Any]] | None:
    if not isinstance(document, dict) or not isinstance(document.get("blocks"), list):
        return None

    parts: list[dict[str, Any]] = []
    previous_block_type: str | None = None
    for block in document["blocks"]:
        if not isinstance(block, dict) or not isinstance(block.get("parts"), list):
            continue

        block_type = block.get("type")
        next_parts: list[dict[str, Any]] = []
        if block_type == "heading":
            next_parts.append({"type": "text", "text": "## "})
        elif block_type == "bullet_item":
            next_parts.append({"type": "text", "text": "- "})

        for part in block["parts"]:
            if not isinstance(part, dict):
                continue
            if part.get("kind") == "text" and isinstance(part.get("text"), str):
                next_parts.append({"type": "text", "text": part["text"]})
                continue
            if part.get("kind") == "fact_ref" and isinstance(part.get("fact_id"), str):
                fact_id = part["fact_id"].strip()
                if fact_id:
                    next_parts.append({"type": "ref", "fact_id": fact_id})

        if not next_parts:
            continue

        if parts:
            separator = (
                "\n"
                if block_type == "bullet_item" and previous_block_type == "bullet_item"
                else "\n\n"
            )
            parts.append({"type": "text", "text": separator})

        parts.extend(next_parts)
        previous_block_type = block_type if isinstance(block_type, str) else None

    return _normalize_parts_list(parts)


def _canonical_parts(item: dict[str, Any]) -> list[dict[str, Any]]:
    # Treat empty normalized lists like "missing parts". DB rows may persist
    # `parts: []`, which must not suppress markdown / legacy document replay.
    parts = _normalize_parts_list(item.get("parts"))
    if parts:
        return parts

    document = item.get("document")
    document_parts = _normalize_parts_list(document)
    if document_parts:
        return document_parts

    legacy_parts = _legacy_document_to_parts(document)
    if legacy_parts:
        return legacy_parts

    text = (
        item.get("markdown_compat")
        or item.get("markdown")
        or item.get("response_summary")
    )
    if isinstance(text, str) and text.strip():
        return [{"type": "text", "text": text}]

    return []


def _is_legacy_placeholder_runway_fact(fact: Any) -> bool:
    if not isinstance(fact, dict):
        return False
    if fact.get("label") != "Runway":
        return False
    if fact.get("tool_name") not in _LEGACY_PLACEHOLDER_RUNWAY_TOOLS:
        return False
    if fact.get("field_path") != "metrics.survival_runway.months":
        return False

    try:
        return float(fact.get("numeric_value")) == 0.0
    except (TypeError, ValueError):
        return False


def _normalize_history_facts(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [
        fact
        for fact in value
        if isinstance(fact, dict) and not _is_legacy_placeholder_runway_fact(fact)
    ]


def _normalize_history_verified_claims(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [claim for claim in value if isinstance(claim, dict)]


def _normalize_history_thinking_steps(value: Any) -> Any:
    if not isinstance(value, list):
        return value

    steps: list[dict[str, Any]] = []
    for step in value:
        if not isinstance(step, dict):
            continue
        normalized_step = dict(step)
        if isinstance(normalized_step.get("evidence"), list):
            normalized_step["evidence"] = _normalize_history_facts(
                normalized_step["evidence"]
            )
        steps.append(normalized_step)
    return steps


async def _hydrate_proposal_groups_from_store(
    groups: Any,
    proposal_service: object | None,
    *,
    actor: str | None,
) -> list[dict[str, Any]]:
    """Overlay live group + row status from ProposalService for replay."""
    from vestry.application.services.proposal_models import (
        document_to_proposal_group_api,
    )

    if proposal_service is None or actor is None or not isinstance(groups, list):
        return (
            [dict(x) for x in groups if isinstance(x, dict)]
            if isinstance(groups, list)
            else []
        )

    out: list[dict[str, Any]] = []
    for raw in groups:
        if not isinstance(raw, dict):
            continue
        gid = raw.get("group_id")
        if not isinstance(gid, str) or not gid.strip():
            out.append(dict(raw))
            continue
        get_doc = getattr(proposal_service, "get_group_document", None)
        if not callable(get_doc):
            out.append(dict(raw))
            continue
        try:
            doc = await get_doc(gid, actor=actor)  # type: ignore[misc]
        except Exception:
            out.append(dict(raw))
            continue
        if doc is None:
            out.append(dict(raw))
            continue
        try:
            out.append(document_to_proposal_group_api(doc))
        except Exception:
            out.append(dict(raw))
    return out


async def _hydrate_approvals_from_proposal_store(
    approvals: Any,
    proposal_service: object | None,
    *,
    actor: str | None,
) -> list[dict[str, Any]]:
    """
    Merge live proposal status from ProposalService.

    Stored `approvals` are stale snapshots.

    Maps domain statuses to UI `ApprovalRequest.status` (pending | approved | rejected).
    """
    if proposal_service is None or actor is None or not isinstance(approvals, list):
        return (
            [x for x in approvals if isinstance(x, dict)]
            if isinstance(approvals, list)
            else []
        )

    out: list[dict[str, Any]] = []
    for raw in approvals:
        if not isinstance(raw, dict):
            continue
        row = dict(raw)
        pid = row.get("proposal_id")
        if not isinstance(pid, str) or not pid.strip():
            out.append(row)
            continue
        try:
            record = await proposal_service.get_proposal(pid, actor=actor)  # type: ignore[attr-defined]
        except Exception:
            out.append(row)
            continue
        if record is None:
            out.append(row)
            continue
        payload = (
            record.model_dump(mode="json") if hasattr(record, "model_dump") else {}
        )
        raw_st = str(payload.get("status") or "")
        if raw_st == "approved":
            row["status"] = "approved"
        elif raw_st in ("rejected", "failed", "expired"):
            row["status"] = "rejected"
        else:
            row["status"] = "pending"
        exec_res = payload.get("execution_result")
        if isinstance(exec_res, dict):
            row["executionResult"] = exec_res
        else:
            row.pop("executionResult", None)
        out.append(row)
    return out


def _normalize_session_history_item(item: dict[str, Any]) -> dict[str, Any]:
    """
    Stable API shape for canonical structured session history.
    """
    facts = _normalize_history_facts(item.get("facts"))
    formula_fact_ids = item.get("formula_fact_ids")
    success = item.get("success")
    proposal_groups: list[Any] = []
    meta = item.get("interaction_metadata")
    if isinstance(meta, dict):
        raw_pg = meta.get("proposal_groups")
        if isinstance(raw_pg, list):
            proposal_groups = raw_pg
    artifacts: list[Any] = []
    if isinstance(meta, dict):
        raw_artifacts = meta.get("artifacts")
        if isinstance(raw_artifacts, list):
            artifacts = raw_artifacts
    return {
        "id": item.get("id"),
        "query": item.get("query"),
        "response_summary": item.get("response_summary"),
        "markdown": item.get("markdown"),
        "markdown_compat": item.get("markdown_compat"),
        "tools_used": item.get("tools_used") or [],
        "output_schema": item.get("output_schema"),
        "source_urls": item.get("source_urls") or [],
        "artifacts": artifacts,
        "thinking_steps": _normalize_history_thinking_steps(item.get("thinking_steps")),
        "thinking_start_ms": item.get("thinking_start_ms"),
        "reasoning_text": item.get("reasoning_text"),
        "references": item.get("references") or [],
        "formulas": item.get("formulas") or {},
        "parts": _canonical_parts(item),
        "facts": facts,
        "verified_claims": _normalize_history_verified_claims(
            item.get("verified_claims")
        ),
        "formula_fact_ids": formula_fact_ids if formula_fact_ids is not None else {},
        "interaction_kind": item.get("interaction_kind") or "chat_turn",
        "interaction_metadata": item.get("interaction_metadata"),
        "approvals": item.get("approvals") or [],
        "proposal_groups": proposal_groups,
        "tool_permissions": item.get("tool_permissions") or [],
        "success": success is not False,
        "feedback_vote": item.get("feedback_vote"),
        "created_at": item.get("created_at"),
    }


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
        session_read_service: SessionReadStateService | None = None,
    ) -> None:
        """
        Initialize with injected dependencies.

        Args:
            history_service: Backend for session/history reads and writes.
            proposal_service: Optional ledger proposal store that hydrates
                approval cards on read.
            session_read_service: Optional durable read-cursor service.
        """
        self._history = history_service
        self._proposal_service = proposal_service
        self._session_read_service = session_read_service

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
        lookup = getattr(self._history, "get_session_summaries", None)
        if callable(lookup):
            if archived:
                raw_rows = await lookup(
                    limit=limit,
                    user_id=user_id,
                    archived=True,
                )
            else:
                raw_rows = await lookup(limit=limit, user_id=user_id)
        else:
            session_ids = await self.get_sessions(limit=limit, user_id=user_id)
            titles, statuses = await self.get_session_title_lookup(
                session_ids,
                user_id=user_id,
            )
            raw_rows = [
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

        rows = [dict(row) for row in raw_rows]
        for row in rows:
            row["needs_input"] = bool(row.get("needs_input", False))
            row["is_unread"] = False

        session_ids = [str(row.get("session_id") or "") for row in rows]
        if self._session_read_service is not None and user_id:
            try:
                read_states = await self._session_read_service.get_states(
                    session_ids,
                    user_id=user_id,
                )
            except Exception as exc:
                logger.warning("session_read_state_lookup_failed", error=str(exc))
            else:
                for row in rows:
                    state = read_states.get(str(row.get("session_id") or ""))
                    if state is not None:
                        row["is_unread"] = state.is_unread

        pending_lookup = getattr(
            self._proposal_service,
            "get_pending_session_ids",
            None,
        )
        if not callable(pending_lookup) or not user_id:
            return rows
        try:
            pending_session_ids = await pending_lookup(session_ids, actor=user_id)
        except Exception as exc:
            logger.warning("session_pending_proposal_lookup_failed", error=str(exc))
            return rows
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
    ) -> list[dict]:
        """
        Get conversation history for a specific session.

        Args:
            session_id: The session identifier.
            limit: Maximum number of interactions to return.

        Returns:
            List of interaction dicts with query and response_summary.
        """
        raw = await self._history.get_session_history(
            session_id=session_id,
            limit=limit,
            user_id=user_id,
        )
        rows = [_normalize_session_history_item(dict(row)) for row in raw]
        if self._proposal_service is not None:
            for item in rows:
                appr = item.get("approvals")
                if isinstance(appr, list) and appr:
                    item["approvals"] = await _hydrate_approvals_from_proposal_store(
                        appr,
                        self._proposal_service,
                        actor=user_id,
                    )
                groups = item.get("proposal_groups")
                if isinstance(groups, list) and groups:
                    item["proposal_groups"] = await _hydrate_proposal_groups_from_store(
                        groups,
                        self._proposal_service,
                        actor=user_id,
                    )
        return rows

    async def delete_session(
        self, session_id: str, *, user_id: str | None = None
    ) -> int:
        """Delete session data in RAG memory."""
        return await self._history.delete_session(session_id, user_id=user_id)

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

    async def get_session_titles(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> dict[str, str]:
        return await self._history.get_session_titles(session_ids, user_id=user_id)

    async def get_session_title_statuses(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> dict[str, dict[str, str | None]]:
        return await self._history.get_session_title_statuses(
            session_ids,
            user_id=user_id,
        )

    async def get_session_title_lookup(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> tuple[dict[str, str], dict[str, dict[str, str | None]]]:
        lookup = getattr(self._history, "get_session_title_lookup", None)
        if callable(lookup):
            return await lookup(session_ids, user_id=user_id)
        titles = await self.get_session_titles(session_ids, user_id=user_id)
        statuses = await self.get_session_title_statuses(
            session_ids,
            user_id=user_id,
        )
        return titles, statuses

# =====================================================
# Factory Function
# =====================================================


def create_analysis_service() -> AnalysisService:
    """
    Factory function to create AnalysisService with default implementations.

    This function exists for quick setup and testing.
    For production, prefer explicit DI via dependency providers.

    Returns:
        AnalysisService with a memory-backed history adapter.
    """
    from vestry.application.services.session_history import MemorySessionHistoryBackend
    from vestry.infrastructure.rag import MemoryService

    return AnalysisService(
        history_service=MemorySessionHistoryBackend(memory_service=MemoryService())
    )
