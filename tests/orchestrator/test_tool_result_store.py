from __future__ import annotations

from pathlib import Path

import pytest


def test_file_tool_result_store_persists_preview_and_fetches_views(
    tmp_path: Path,
) -> None:
    from vestry.orchestrator.tool_result_store import FileToolResultStore

    store = FileToolResultStore(base_dir=tmp_path)
    output = {
        "summary": "Analyzing financials",
        "metrics": {
            "runway_months": 7.5,
            "avg_burn": 12_500,
        },
        "rows": [
            {
                "month": "2026-01",
                "net_cash_flow": -18_200,
                "literal": '晚餐🍜 "quoted" \\ path\nnext',
            },
            {"month": "2026-02", "net_cash_flow": -17_950},
        ],
    }

    reference = store.persist(
        session_id="sess-1",
        call_id="call-1",
        tool_name="financial_health",
        output=output,
        summary="Analyzing financials",
        reference_kind="json_ref",
        fetch_tool_name="tool_result_fetch",
    )

    reference_payload = reference.to_payload()
    assert "content_hash" not in reference_payload
    assert reference_payload["kind"] == "tool_result_reference"
    assert reference_payload["reference_id"] == reference.reference_id
    assert reference_payload["tool_name"] == "financial_health"
    assert reference_payload["fetch_tool"] == "tool_result_fetch"
    assert reference_payload["preview"] == {
        "summary": "Analyzing financials",
        "key_metrics": {
            "metrics.runway_months": 7.5,
            "metrics.avg_burn": 12_500,
            "rows.length": 2,
        },
    }
    assert "path" not in reference.to_dict()

    preview = store.fetch(
        session_id="sess-1",
        reference_id=reference.reference_id,
        view="preview",
    )
    assert preview == {
        "kind": "tool_result_fetch_result",
        "reference_id": reference.reference_id,
        "tool_name": "financial_health",
        "view": "preview",
        "value": {
            "summary": "Analyzing financials",
            "key_metrics": {
                "metrics.runway_months": 7.5,
                "metrics.avg_burn": 12_500,
                "rows.length": 2,
            },
        },
    }

    full = store.fetch(
        session_id="sess-1",
        reference_id=reference.reference_id,
        view="full",
    )
    assert full["value"] == output

    selected = store.fetch(
        session_id="sess-1",
        reference_id=reference.reference_id,
        view="full",
        select_path="metrics.runway_months",
    )
    assert selected == {
        "kind": "tool_result_fetch_result",
        "reference_id": reference.reference_id,
        "tool_name": "financial_health",
        "view": "full",
        "selected_path": "metrics.runway_months",
        "value": 7.5,
    }


def test_file_tool_result_store_rejects_cross_session_fetch(tmp_path: Path) -> None:
    from vestry.orchestrator.tool_result_store import FileToolResultStore

    store = FileToolResultStore(base_dir=tmp_path)
    reference = store.persist(
        session_id="sess-a",
        call_id="call-1",
        tool_name="financial_health",
        output={"summary": "Analyzing financials"},
        summary="Analyzing financials",
        reference_kind="json_ref",
        fetch_tool_name="tool_result_fetch",
    )

    with pytest.raises(PermissionError):
        store.fetch(
            session_id="sess-b",
            reference_id=reference.reference_id,
            view="full",
        )


def test_file_tool_result_store_rejects_path_traversal_reference_ids(
    tmp_path: Path,
) -> None:
    from vestry.orchestrator.tool_result_store import FileToolResultStore

    store = FileToolResultStore(base_dir=tmp_path)

    with pytest.raises(ValueError):
        store.fetch(
            session_id="sess-1",
            reference_id="../../secrets",
            view="full",
        )


def test_file_tool_result_store_reports_invalid_list_select_path(
    tmp_path: Path,
) -> None:
    from vestry.orchestrator.tool_result_store import FileToolResultStore

    store = FileToolResultStore(base_dir=tmp_path)
    reference = store.persist(
        session_id="sess-1",
        call_id="call-1",
        tool_name="budget_history_read",
        output={"categories": [{"name": "餐饮"}]},
        summary="Budget history",
        reference_kind="json_ref",
        fetch_tool_name="tool_result_fetch",
    )

    result = store.fetch(
        session_id="sess-1",
        reference_id=reference.reference_id,
        view="full",
        select_path="categories.1.name",
    )

    assert result["kind"] == "tool_result_fetch_path_unavailable"
    assert result["path_error"] == {
        "reason": "list_index_out_of_range",
        "selected_path": "categories.1.name",
        "container_path": "categories",
        "segment": "1",
        "requested_index": 1,
        "available_length": 1,
        "valid_index_range": "0-0",
    }
    assert result["preview"] == {
        "summary": "Budget history",
        "key_metrics": {"categories.length": 1},
    }


def test_runtime_repair_bypasses_success_projection_and_omits_internal_diagnostics():
    from types import SimpleNamespace

    from vestry.orchestrator.tool_outcome import ToolOutcome
    from vestry.orchestrator.tool_result_store import project_tool_model_output

    def projector(_output):
        pytest.fail("A non-executed input error cannot satisfy a success schema")

    definition = SimpleNamespace(results=SimpleNamespace(model_projector=projector))
    rejected = ToolOutcome.input_rejected(
        tool_name="ask_user_question",
        summary="Duplicate option label",
        details={
            "retryable": True,
            "recovery": {
                "code": "duplicate_option_label",
                "validation_path": "$.questions[0].options[1].label",
                "instruction": "Use a distinct label.",
            },
        },
    )
    payload = rejected.public_payload()
    assert project_tool_model_output(payload, definition) == payload
    assert "availability" not in payload
    assert "internal_error_type" not in payload

    failure = ToolOutcome.handler_failed(
        tool_name="ask_user_question",
        error_type="InternalPrivateType",
        error_code="question_handler_failed",
        summary="Unable to execute question.",
    )
    assert "InternalPrivateType" not in str(
        project_tool_model_output(failure.public_payload(), definition)
    )


def test_default_model_result_budget_preserves_full_financial_rows(tmp_path):
    import json

    from vestry.orchestrator.tool_result_store import (
        DEFAULT_MODEL_TOOL_RESULT_CHARS,
        FileToolResultStore,
        prepare_tool_result,
    )
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState

    store = FileToolResultStore(base_dir=tmp_path)
    output = {"rows": [{"amount": i, "memo": "x" * 100} for i in range(500)]}
    prepared = prepare_tool_result(
        call_id="large",
        tool_name="read",
        output=output,
        tool_def=None,
        tool_result_store=store,
        tool_runtime_state=ToolRuntimeState(),
        session_id="s",
        aggregate_budget_chars=DEFAULT_MODEL_TOOL_RESULT_CHARS,
        summary="500 real rows",
    )
    assert prepared.reference is not None
    assert prepared.event_output == output
    assert prepared.model_output["kind"] == "tool_result_reference"
    path = tmp_path / "s" / f"{prepared.reference.reference_id}.json"
    artifact = json.loads(path.read_text())
    assert artifact["output"] == output
    assert json.loads(prepared.serialized_model_output) == prepared.model_output
    identifier = prepared.reference.reference_id
    assert (
        store.fetch(session_id="s", reference_id=identifier, view="full")["kind"]
        == "tool_result_json_page"
    )
    assert (
        store.fetch(
            session_id="s", reference_id=identifier, view="full", select_path="rows.499"
        )["value"]
        == output["rows"][499]
    )


@pytest.mark.parametrize("selection", ["message", ["message", "context.currency"]])
def test_large_selected_json_is_losslessly_paged_within_its_session(
    tmp_path, selection
):
    import json

    from vestry.orchestrator.tool_result_store import FileToolResultStore

    store = FileToolResultStore(base_dir=tmp_path, max_fetch_chars=9)
    body = '秋田 "HK$72" 🥢\n' * 10
    ref = store.persist(
        session_id="lunch",
        call_id="read",
        tool_name="gmail_read_email",
        output={"message": body, "context": {"currency": "HKD"}},
        summary="notification",
        reference_kind="json_ref",
        fetch_tool_name="tool_result_fetch",
    )
    args = {"reference_id": ref.reference_id, "view": "full", "select_path": selection}
    offset = None
    pages = []
    while True:
        page = store.fetch(session_id="lunch", **args, offset=offset)
        assert len(page["json_text"]) <= 9 and page["offset"] == sum(map(len, pages))
        pages.append(page["json_text"])
        offset = page["next_offset"]
        if offset is None:
            break
    expected = (
        body
        if isinstance(selection, str)
        else {"message": body, "context.currency": "HKD"}
    )
    assert json.loads("".join(pages)) == expected
    missing = store.fetch(
        session_id="lunch",
        reference_id=ref.reference_id,
        select_path=["message", "context.missing"],
    )
    assert missing["path_error"]["selected_path"] == "context.missing"
    with pytest.raises(PermissionError):
        store.fetch(session_id="other", **args, offset=9)
    with pytest.raises(ValueError, match="offset"):
        store.fetch(session_id="lunch", **args, offset=sum(map(len, pages)))
