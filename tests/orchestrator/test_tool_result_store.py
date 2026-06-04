from __future__ import annotations

from pathlib import Path

import pytest


def test_file_tool_result_store_persists_preview_and_fetches_views(tmp_path: Path) -> None:
    from vestry.orchestrator.tool_result_store import FileToolResultStore

    store = FileToolResultStore(base_dir=tmp_path)
    output = {
        "summary": "Analyzing financials",
        "metrics": {
            "runway_months": 7.5,
            "avg_burn": 12_500,
        },
        "rows": [
            {"month": "2026-01", "net_cash_flow": -18_200},
            {"month": "2026-02", "net_cash_flow": -17_950},
        ],
    }

    reference = store.persist(
        session_id="sess-1",
        call_id="call-1",
        tool_name="quant_deep_scan",
        output=output,
        summary="Analyzing financials",
        reference_kind="json_ref",
        fetch_tool_name="tool_result_fetch",
    )

    reference_payload = reference.to_payload()
    assert reference_payload["kind"] == "tool_result_reference"
    assert reference_payload["reference_id"] == reference.reference_id
    assert reference_payload["tool_name"] == "quant_deep_scan"
    assert reference_payload["fetch_tool"] == "tool_result_fetch"
    assert reference_payload["preview"] == {
        "summary": "Analyzing financials",
        "key_metrics": {
            "metrics.runway_months": 7.5,
            "metrics.avg_burn": 12_500,
            "rows.length": 2,
        },
    }
    assert Path(reference.path).exists()

    preview = store.fetch(
        session_id="sess-1",
        reference_id=reference.reference_id,
        view="preview",
    )
    assert preview == {
        "kind": "tool_result_fetch_result",
        "reference_id": reference.reference_id,
        "tool_name": "quant_deep_scan",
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
        "tool_name": "quant_deep_scan",
        "view": "full",
        "selected_path": "metrics.runway_months",
        "value": 7.5,
    }

    path_view = store.fetch(
        session_id="sess-1",
        reference_id=reference.reference_id,
        view="path",
    )
    assert path_view == {
        "kind": "tool_result_fetch_result",
        "reference_id": reference.reference_id,
        "tool_name": "quant_deep_scan",
        "view": "path",
        "value": reference.path,
    }


def test_file_tool_result_store_rejects_cross_session_fetch(tmp_path: Path) -> None:
    from vestry.orchestrator.tool_result_store import FileToolResultStore

    store = FileToolResultStore(base_dir=tmp_path)
    reference = store.persist(
        session_id="sess-a",
        call_id="call-1",
        tool_name="quant_deep_scan",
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
        tool_name="quant_get_budget_diagnostics",
        output={"categories": [{"name": "餐饮"}]},
        summary="Budget diagnostics",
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
        "summary": "Budget diagnostics",
        "key_metrics": {"categories.length": 1},
    }
