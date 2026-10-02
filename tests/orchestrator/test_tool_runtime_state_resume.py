from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from vestry.runtime.turn_coordinator import TurnCoordinator


def _sample_result_ref(*, reference_id: str = "tr_123") -> dict[str, object]:
    return {
        "reference_id": reference_id,
        "session_id": "sess-1",
        "tool_name": "tool_search",
        "call_id": "call_search_1",
        "path": f"/tmp/tool-results/{reference_id}.json",
        "content_hash": "abc123",
        "size_bytes": 2048,
        "created_at": "2026-03-31T00:00:00+00:00",
        "summary": "Discovered search results",
        "preview": {"summary": "Discovered search results"},
        "reference_kind": "json_ref",
        "fetch_tool_name": "tool_result_fetch",
    }


def test_runtime_state_merge_prefers_newer_replacement_for_same_call_id() -> None:
    from vestry.orchestrator.tool_runtime_state import merge_tool_runtime_state_payloads

    older_state = {
        "discovered_capabilities": [],
        "permission_overrides": {},
        "content_replacements": [
            {
                "call_id": "call_search_1",
                "tool_name": "tool_search",
                "persisted": False,
                "original_char_count": 512,
                "model_char_count": 512,
                "reference_id": None,
                "replacement_reason": None,
            }
        ],
        "tool_result_refs": [],
    }
    newer_state = {
        "discovered_capabilities": [
            {
                "tool_ref": "synthetic_read@1",
                "schema_digest": "sha256:schema",
                "catalog_revision": "sha256:catalog",
                "discovered_at_turn": 1,
                "source": "bm25",
            }
        ],
        "permission_overrides": {},
        "content_replacements": [
            {
                "call_id": "call_search_1",
                "tool_name": "tool_search",
                "persisted": True,
                "original_char_count": 16_384,
                "model_char_count": 384,
                "reference_id": "tr_123",
                "replacement_reason": "persist_above_chars",
            }
        ],
        "tool_result_refs": [_sample_result_ref()],
    }

    merged = merge_tool_runtime_state_payloads([older_state, newer_state])

    assert merged is not None
    assert [grant["tool_ref"] for grant in merged["discovered_capabilities"]] == [
        "synthetic_read@1"
    ]
    assert merged["content_replacements"] == [
        {
            "call_id": "call_search_1",
            "tool_name": "tool_search",
            "persisted": True,
            "original_char_count": 16_384,
            "model_char_count": 384,
            "reference_id": "tr_123",
            "replacement_reason": "persist_above_chars",
        }
    ]
    assert [reference["reference_id"] for reference in merged["tool_result_refs"]] == [
        "tr_123"
    ]


def test_tool_runtime_state_marks_passthrough_replacements_as_resume_state() -> None:
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState

    state = ToolRuntimeState()
    state.record_passthrough(
        call_id="call_scan_1",
        tool_name="context_preflight",
        original_char_count=320,
        model_char_count=320,
    )

    assert state.has_persisted_state is True


def test_active_skills_resume_with_the_turn_but_not_a_later_turn() -> None:
    from vestry.orchestrator.tool_runtime_state import (
        ToolRuntimeState,
        merge_tool_runtime_state_payloads,
    )

    state = ToolRuntimeState(active_skills=["budget-reallocation"])

    assert state.has_persisted_state is True
    assert ToolRuntimeState.from_dict(state.to_dict()).active_skills == [
        "budget-reallocation"
    ]
    assert state.to_session_dict() is None

    restored = merge_tool_runtime_state_payloads(
        [
            {
                "discovered_capabilities": [],
                "permission_overrides": {},
                "invoked_skills": [{"skill_id": "budget-reallocation"}],
                "active_skills": ["budget-reallocation"],
                "content_replacements": [],
                "tool_result_refs": [],
            }
        ]
    )

    assert restored is not None
    assert "active_skills" not in restored
    assert restored["invoked_skills"] == [{"skill_id": "budget-reallocation"}]


def test_session_runtime_state_merge_drops_turn_terminal_finalizations() -> None:
    from vestry.automation.publication import AutomationFinalizationDraft
    from vestry.orchestrator.tool_runtime_state import (
        ToolRuntimeState,
        merge_tool_runtime_state_payloads,
    )

    first = ToolRuntimeState(
        automation_finalization=AutomationFinalizationDraft(
            title="First headline",
            summary="The first summary describes the first report.",
            body_markdown="First report.",
        )
    ).to_dict()
    second = ToolRuntimeState(
        automation_finalization=AutomationFinalizationDraft(
            title="Second headline",
            summary="The second summary describes another report.",
            body_markdown="Second report.",
        )
    ).to_dict()

    assert merge_tool_runtime_state_payloads([first, second]) is None


def test_runtime_state_has_distinct_durable_and_session_projections() -> None:
    from vestry.automation.publication import AutomationFinalizationDraft
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState

    state = ToolRuntimeState(
        invoked_skills=[{"skill_id": "dream-profile"}],
        automation_finalization=AutomationFinalizationDraft(
            title="Dream profile refreshed",
            summary="The current Dream profile was evaluated.",
            body_markdown="Dream profile evaluation complete.",
        ),
    )
    state.record_nonretryable_tool_failure(
        tool_name="analysis_exec",
        error_code="analysis_manifest_invalid",
    )

    assert "automation_finalization" in state.to_dict()
    assert "nonretryable_tool_failures" in state.to_dict()
    assert state.to_session_dict() == {
        "discovered_capabilities": [],
        "permission_overrides": {},
        "invoked_skills": [{"skill_id": "dream-profile"}],
        "content_replacements": [],
        "tool_result_refs": [],
    }


@pytest.mark.asyncio
async def test_turn_coordinator_merges_tool_state_from_committed_interactions() -> (
    None
):
    older_finalization = {
        "title": "Older completed report",
        "summary": "This terminal receipt belongs to the older interaction.",
        "body_markdown": "Older report body.",
    }
    newer_finalization = {
        "title": "Newer completed report",
        "summary": "This terminal receipt belongs to the latest interaction.",
        "body_markdown": "Newer report body.",
    }
    older_state = {
        "discovered_capabilities": [
            {
                "tool_ref": "synthetic_read@1",
                "schema_digest": "sha256:schema",
                "catalog_revision": "sha256:catalog",
                "discovered_at_turn": 1,
                "source": "bm25",
            }
        ],
        "permission_overrides": {"call-gated-1": "deny"},
        "content_replacements": [
            {
                "call_id": "call_search_1",
                "tool_name": "tool_search",
                "persisted": True,
                "original_char_count": 16_384,
                "model_char_count": 384,
                "reference_id": "tr_123",
                "replacement_reason": "persist_above_chars",
            }
        ],
        "tool_result_refs": [_sample_result_ref()],
        "automation_finalization": older_finalization,
    }
    recent_state = {
        "discovered_capabilities": [],
        "permission_overrides": {"call-gated-1": "allow"},
        "content_replacements": [
            {
                "call_id": "call_scan_1",
                "tool_name": "context_preflight",
                "persisted": False,
                "original_char_count": 320,
                "model_char_count": 320,
                "reference_id": None,
                "replacement_reason": None,
            }
        ],
        "tool_result_refs": [],
        "automation_finalization": newer_finalization,
    }
    memory = SimpleNamespace(
        retrieve_session_history=AsyncMock(
            return_value=[
                SimpleNamespace(
                    interaction_metadata={"tool_runtime_state": recent_state}
                ),
                SimpleNamespace(
                    interaction_metadata={"tool_runtime_state": older_state}
                ),
            ]
        ),
    )
    coordinator = TurnCoordinator(
        loop=SimpleNamespace(),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,
    )

    restored = await coordinator._restore_tool_runtime_state("sess-1")

    assert restored is not None
    assert [grant["tool_ref"] for grant in restored["discovered_capabilities"]] == [
        "synthetic_read@1"
    ]
    assert restored["permission_overrides"] == {"call-gated-1": "allow"}
    assert {record["call_id"] for record in restored["content_replacements"]} == {
        "call_scan_1",
        "call_search_1",
    }
    assert {
        reference["reference_id"] for reference in restored["tool_result_refs"]
    } == {"tr_123"}
    assert "automation_finalization" not in restored
