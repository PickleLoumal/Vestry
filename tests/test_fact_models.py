"""Contract tests for schema-guided streaming payloads."""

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
    DataReference,
    FactRow,
    NarrativeBlock,
    NarrativeDocument,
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
        "display_order": 1,
    }
    payload.update(overrides)
    return payload


def test_fact_row_contract_shape() -> None:
    row = FactRow(
        **_fact_row_payload(),
    )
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
        "display_order",
    }
    assert data["id"] == "fact-net-worth"
    assert data["source"] == "quant"
    assert data["kind"] == "metric"
    assert data["label"] == "Net Worth"
    assert data["numeric_value"] == 3480000.0
    assert data["display_value"] == "HKD 3.48M"
    assert data["unit"] == "currency"
    assert data["currency"] == "HKD"
    assert data["query_timestamp"] == "2026-03-23T10:15:00Z"
    assert data["tool_name"] == "get_net_worth"
    assert data["api_endpoint"] == "ledger_sql/get_net_worth"
    assert data["field_path"] == "summary.net_worth"
    assert data["raw_fields"] == ["assets_total", "liabilities_total"]
    assert data["url"] is None
    assert data["calculation_method"] == "assets - liabilities"
    assert data["confidence"] == 0.98
    assert data["fact_scope"] == "user_financial"
    assert data["group"] == "balance_sheet"
    assert data["display_order"] == 1

    with pytest.raises(ValidationError):
        FactRow(**_fact_row_payload(source="invalid"))  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        FactRow(**_fact_row_payload(kind="unknown"))  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        FactRow(**_fact_row_payload(fact_scope="portfolio"))  # type: ignore[arg-type]


def test_narrative_block_v1_shape() -> None:
    block = NarrativeBlock(
        id="block-summary",
        type="paragraph",
        parts=[
            {"kind": "text", "text": "Liquidity remains healthy."},
            {"kind": "fact_ref", "fact_id": "fact-net-worth"},
        ],
    )
    dumped = block.model_dump(mode="python")
    assert dumped == {
        "id": "block-summary",
        "type": "paragraph",
        "parts": [
            {"kind": "text", "text": "Liquidity remains healthy."},
            {"kind": "fact_ref", "fact_id": "fact-net-worth"},
        ],
    }

    NarrativeBlock(id="heading-1", type="heading", parts=[{"kind": "text", "text": "Summary"}])
    NarrativeBlock(
        id="bullet-1",
        type="bullet_item",
        parts=[{"kind": "text", "text": "Diversify cash holdings"}],
    )

    with pytest.raises(ValidationError):
        NarrativeBlock(
            id="bad-block",
            type="table",
            parts=[{"kind": "text", "text": "no"}],
        )  # type: ignore[arg-type]


def test_narrative_document_holds_v1_blocks() -> None:
    doc = NarrativeDocument(
        blocks=[
            NarrativeBlock(
                id="heading-1",
                type="heading",
                parts=[{"kind": "text", "text": "Summary"}],
            ),
            NarrativeBlock(
                id="para-1",
                type="paragraph",
                parts=[{"kind": "text", "text": "Body."}],
            ),
        ]
    )
    assert len(doc.blocks) == 2
    assert doc.blocks[0].id == "heading-1"
    assert doc.blocks[0].type == "heading"
    assert doc.blocks[1].parts == [{"kind": "text", "text": "Body."}]


def test_result_chunk_exposes_structured_payload_fields() -> None:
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
    doc = NarrativeDocument(
        blocks=[
            NarrativeBlock(
                id="para-1",
                type="paragraph",
                parts=[
                    {"kind": "text", "text": "Runway remains stable."},
                    {"kind": "fact_ref", "fact_id": "f-runway"},
                ],
            )
        ],
    )
    chunk = ResultChunk(
        markdown="# Primary",
        markdown_compat="# Legacy mirror",
        source_urls=["https://example.com/a"],
        formulas={"runway": r"R = \frac{C}{B}"},
        formula_fact_ids={"runway": ["f-runway"]},
        references=[ref],
        facts=[fact],
        document=doc,
        stream_version="sse-v1",
    )
    dumped = chunk.model_dump(mode="python")
    assert dumped["markdown"] == "# Primary"
    assert dumped["markdown_compat"] == "# Legacy mirror"
    assert dumped["source_urls"] == ["https://example.com/a"]
    assert dumped["formulas"] == {"runway": r"R = \frac{C}{B}"}
    assert dumped["formula_fact_ids"] == {"runway": ["f-runway"]}
    assert len(dumped["references"]) == 1
    assert dumped["references"][0]["id"] == 1
    assert len(dumped["facts"]) == 1
    assert dumped["facts"][0]["id"] == "f-runway"
    assert dumped["facts"][0]["kind"] == "metric"
    assert dumped["facts"][0]["display_value"] == "6 mo"
    assert dumped["document"] is not None
    assert len(dumped["document"]["blocks"]) == 1
    assert dumped["document"]["blocks"][0]["id"] == "para-1"
    assert dumped["document"]["blocks"][0]["parts"][1]["fact_id"] == "f-runway"
    assert dumped["stream_version"] == "sse-v1"


def test_result_chunk_defaults_for_new_fields() -> None:
    chunk = ResultChunk(markdown="only")
    assert chunk.markdown_compat is None
    assert chunk.facts == []
    assert chunk.document is None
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
