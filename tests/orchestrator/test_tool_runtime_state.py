from __future__ import annotations

from vestry.orchestrator.tool_runtime_state import (
    DiscoveredCapability,
    ToolRuntimeState,
    merge_tool_runtime_state_payloads,
)


def test_discovery_recency_survives_resume_and_session_merge() -> None:
    def grant(name: str, turn: int) -> DiscoveredCapability:
        return DiscoveredCapability(name, "schema", "catalog", turn, "bm25")

    first = ToolRuntimeState()
    first.grant_capability(grant("z-tool", 1))
    first.grant_capability(grant("a-tool", 2))
    first.grant_capability(grant("z-tool", 3))
    restored = ToolRuntimeState.from_dict(first.to_dict())
    assert list(restored.discovered_capabilities) == ["a-tool", "z-tool"]

    next_state = ToolRuntimeState()
    next_state.grant_capability(grant("a-tool", 4))
    merged = ToolRuntimeState.from_dict(
        merge_tool_runtime_state_payloads((restored.to_dict(), next_state.to_dict()))
    )
    assert list(merged.discovered_capabilities) == ["z-tool", "a-tool"]
    assert merged.discovered_capabilities["a-tool"].discovered_at_turn == 4


def test_uncertain_operation_is_durable_but_does_not_cross_user_intents() -> None:
    state = ToolRuntimeState()
    state.record_uncertain_operation("connection:tool:arguments", "write_timeout")
    assert state.has_persisted_state
    assert not state.is_empty
    assert ToolRuntimeState.from_dict(state.to_dict()).uncertain_tool_operations == {
        "connection:tool:arguments": "write_timeout"
    }
    assert state.to_session_dict() is None
    state.permission_overrides["call-1"] = "allow"
    projected = state.to_session_dict()
    assert projected is not None
    assert "uncertain_tool_operations" not in projected
    assert not ToolRuntimeState.from_dict(
        merge_tool_runtime_state_payloads((state.to_dict(),))
    ).uncertain_tool_operations


def _sample_ref():
    from vestry.orchestrator.tool_runtime_state import ToolResultRef

    return ToolResultRef(
        reference_id="tr_123",
        session_id="sess-1",
        tool_name="quant_deep_scan",
        call_id="call-1",
        path="/tmp/tool-results/tr_123.json",
        content_hash="abc123",
        size_bytes=1024,
        created_at="2026-03-31T00:00:00+00:00",
        summary="Analyzing financials",
        preview={
            "summary": "Analyzing financials",
            "key_metrics": {"metrics.runway_months": 7.5},
        },
        reference_kind="json_ref",
        fetch_tool_name="tool_result_fetch",
    )


def test_tool_runtime_state_freezes_content_replacement_decisions() -> None:
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState

    state = ToolRuntimeState()
    reference = _sample_ref()

    first = state.record_reference(
        call_id="call-1",
        tool_name="quant_deep_scan",
        original_char_count=16_384,
        model_char_count=384,
        reference=reference,
        replacement_reason="persist_above_chars",
    )

    second = state.record_passthrough(
        call_id="call-1",
        tool_name="quant_deep_scan",
        original_char_count=120,
        model_char_count=120,
    )

    assert second == first
    assert state.replacement_for_call("call-1") == first
    assert state.reference_for_call("call-1") == reference
    assert state.reference_for_id("tr_123") == reference


def test_tool_runtime_state_round_trips_serialized_refs_and_replacements() -> None:
    from vestry.orchestrator.tool_runtime_state import (
        DiscoveredCapability,
        ToolRuntimeState,
    )

    reference = _sample_ref()
    state = ToolRuntimeState(
        discovered_capabilities={
            "quant_deep_scan@1": DiscoveredCapability(
                tool_ref="quant_deep_scan@1",
                schema_digest="sha256:schema",
                catalog_revision="sha256:catalog",
                discovered_at_turn=2,
                source="bm25",
            )
        },
        permission_overrides={"call-approve-1": "allow"},
    )
    state.record_reference(
        call_id="call-1",
        tool_name="quant_deep_scan",
        original_char_count=16_384,
        model_char_count=384,
        reference=reference,
        replacement_reason="aggregate_budget",
    )
    state.record_passthrough(
        call_id="call-2",
        tool_name="quant_get_balance",
        original_char_count=128,
        model_char_count=128,
    )
    state.record_nonretryable_tool_failure(
        tool_name="analysis_exec",
        error_code="analysis_manifest_invalid",
    )

    payload = state.to_dict()
    restored = ToolRuntimeState.from_dict(payload)

    assert restored.to_dict() == payload
    assert set(restored.discovered_capabilities) == {"quant_deep_scan@1"}
    assert restored.permission_overrides == {"call-approve-1": "allow"}
    assert restored.nonretryable_failure_for("analysis_exec") == (
        "analysis_manifest_invalid"
    )
    assert restored.reference_for_id("tr_123") == reference
    assert restored.replacement_for_call("call-2") is not None
    assert restored.replacement_for_call("call-2").persisted is False
