"""Contract tests for streaming payload models."""

from __future__ import annotations

import ast
import sys
import types
from pathlib import Path

import pytest
from pydantic import ValidationError

import vestry

# Import streaming without loading vestry.presentation (avoids FastAPI app import).
_root = Path(vestry.__file__).resolve().parent
_presentation = _root / "presentation"
_schemas = _presentation / "schemas"
_streaming = _schemas / "streaming.py"
if "vestry.presentation" not in sys.modules:
    _vp = types.ModuleType("vestry.presentation")
    _vp.__path__ = [str(_presentation)]
    sys.modules["vestry.presentation"] = _vp
if "vestry.presentation.schemas" not in sys.modules:
    _vs = types.ModuleType("vestry.presentation.schemas")
    _vs.__path__ = [str(_schemas)]
    sys.modules["vestry.presentation.schemas"] = _vs

from vestry.presentation.schemas.streaming import (  # noqa: E402
    AnalysisArtifactRefPart,
    AnalysisProposalRefPart,
    AnalysisRefPart,
    AnalysisTextPart,
    DataReference,
    FactRow,
    ResultChunk,
)


def _fact_row_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": "fact-net-worth",
        "source": "quant",
        "kind": "metric",
        "label": "Net Worth",
        "numeric_value": 3480000.0,
        "display_value": "HKD 3.48M",
        "unit": "currency",
        "currency": "HKD",
        "query_timestamp": "2026-03-23T10:15:00Z",
        "tool_name": "get_net_worth",
        "api_endpoint": "ledger_sql/get_net_worth",
        "field_path": "summary.net_worth",
        "raw_fields": ["assets_total", "liabilities_total"],
        "url": None,
        "calculation_method": "assets - liabilities",
        "confidence": 0.98,
        "fact_scope": "user_financial",
        "group": "balance_sheet",
        "metadata": {"account_name": "HSBC Pulse HKD"},
        "display_order": 1,
    }
    payload.update(overrides)
    return payload


def test_fact_row_contract_shape() -> None:
    row = FactRow(**_fact_row_payload())
    data = row.model_dump(mode="python")
    assert set(data) == {
        "id",
        "source",
        "kind",
        "label",
        "numeric_value",
        "display_value",
        "unit",
        "currency",
        "query_timestamp",
        "tool_name",
        "api_endpoint",
        "field_path",
        "raw_fields",
        "url",
        "calculation_method",
        "confidence",
        "fact_scope",
        "group",
        "metadata",
        "display_order",
    }
    assert data["id"] == "fact-net-worth"
    assert data["display_value"] == "HKD 3.48M"

    with pytest.raises(ValidationError):
        FactRow(**_fact_row_payload(source="invalid"))  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        FactRow(**_fact_row_payload(kind="unknown"))  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        FactRow(**_fact_row_payload(fact_scope="portfolio"))  # type: ignore[arg-type]

    for invalid_confidence in (-0.01, 1.01):
        with pytest.raises(ValidationError):
            FactRow(**_fact_row_payload(confidence=invalid_confidence))


def test_analysis_part_v2_shape() -> None:
    text = AnalysisTextPart(text="Liquidity remains healthy.")
    ref = AnalysisRefPart(fact_id="fact-net-worth")
    artifact_ref = AnalysisArtifactRefPart(artifact_id="table-travel")
    proposal_ref = AnalysisProposalRefPart(group_id="proposal-group-1")

    assert text.model_dump(mode="python") == {
        "type": "text",
        "text": "Liquidity remains healthy.",
    }
    assert ref.model_dump(mode="python") == {
        "type": "ref",
        "fact_id": "fact-net-worth",
    }
    assert artifact_ref.model_dump(mode="python") == {
        "type": "artifact_ref",
        "artifact_id": "table-travel",
    }
    assert proposal_ref.model_dump(mode="python") == {
        "type": "proposal_ref",
        "group_id": "proposal-group-1",
    }

    with pytest.raises(ValidationError):
        AnalysisRefPart(fact_id="")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        AnalysisArtifactRefPart(artifact_id="")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        AnalysisProposalRefPart(group_id="")  # type: ignore[arg-type]


def test_result_chunk_exposes_flat_parts_and_formula_fields() -> None:
    ref = DataReference(
        id=1,
        source="quant",
        label="Runway",
        value="6 mo",
    )
    fact = FactRow(
        **_fact_row_payload(
            id="f-runway",
            label="Runway",
            numeric_value=6.0,
            display_value="6 mo",
            unit="months",
            currency=None,
            tool_name="runway_analysis",
            api_endpoint="ledger_sql/get_runway",
            field_path="runway.months",
            raw_fields=["cash_balance", "burn_rate"],
            calculation_method="cash_balance / burn_rate",
            confidence=None,
            fact_scope="derived",
            group="runway",
            display_order=2,
        )
    )
    chunk = ResultChunk(
        markdown="# Primary",
        markdown_compat="# Legacy mirror",
        source_urls=["https://example.com/a"],
        formulas={"runway": r"R = \frac{C}{B}"},
        formula_fact_ids={"runway": ["f-runway"]},
        references=[ref],
        facts=[fact],
        parts=[
            AnalysisTextPart(text="Runway remains stable."),
            AnalysisRefPart(fact_id="f-runway"),
            AnalysisArtifactRefPart(artifact_id="table-travel"),
            AnalysisProposalRefPart(group_id="proposal-group-1"),
        ],
        stream_version="sse-v2",
    )
    dumped = chunk.model_dump(mode="python")
    assert dumped["markdown"] == "# Primary"
    assert dumped["markdown_compat"] == "# Legacy mirror"
    assert dumped["source_urls"] == ["https://example.com/a"]
    assert dumped["formulas"] == {"runway": r"R = \frac{C}{B}"}
    assert dumped["formula_fact_ids"] == {"runway": ["f-runway"]}
    assert len(dumped["references"]) == 1
    assert dumped["references"][0]["id"] == 1
    assert dumped["facts"][0]["id"] == "f-runway"
    assert dumped["parts"] == [
        {"type": "text", "text": "Runway remains stable."},
        {"type": "ref", "fact_id": "f-runway"},
        {"type": "artifact_ref", "artifact_id": "table-travel"},
        {"type": "proposal_ref", "group_id": "proposal-group-1"},
    ]
    assert dumped["stream_version"] == "sse-v2"


def test_result_chunk_defaults_for_new_fields() -> None:
    chunk = ResultChunk(markdown="only")
    assert chunk.markdown_compat is None
    assert chunk.facts == []
    assert chunk.parts is None
    assert chunk.formula_fact_ids == {}
    assert chunk.stream_version is None
    assert chunk.source_urls == []
    assert chunk.formulas == {}
    assert chunk.references == []


def test_log_chunk_declares_elapsed_ms_and_phase_once() -> None:
    tree = ast.parse(_streaming.read_text())
    log_chunk = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "LogChunk"
    )
    field_names = [
        stmt.target.id
        for stmt in log_chunk.body
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
    ]
    assert field_names.count("elapsed_ms") == 1
    assert field_names.count("phase") == 1
