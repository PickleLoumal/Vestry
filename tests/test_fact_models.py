"""Contract tests for schema-guided streaming payloads (FactRow, Narrative*, ResultChunk)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from vestry.presentation.schemas.streaming import (
    DataReference,
    FactRow,
    NarrativeBlock,
    NarrativeDocument,
    ResultChunk,
)


def test_fact_row_fields_and_source_literal() -> None:
    row = FactRow(
        id="fact-net-worth",
        source="quant",
        label="Net Worth",
        value="HKD 3.48M",
    )
    data = row.model_dump(mode="python")
    assert data["id"] == "fact-net-worth"
    assert data["source"] == "quant"
    assert data["label"] == "Net Worth"
    assert data["value"] == "HKD 3.48M"

    FactRow(id="x", source="calc", label="L", value="V")
    FactRow(id="x", source="scout", label="L", value="V")

    with pytest.raises(ValidationError):
        FactRow(id="x", source="invalid", label="L", value="V")  # type: ignore[arg-type]


def test_narrative_block_type_literal() -> None:
    NarrativeBlock(type="paragraph", text="Hello")
    NarrativeBlock(type="heading", text="Title")
    NarrativeBlock(type="bullet_item", text="- item")

    with pytest.raises(ValidationError):
        NarrativeBlock(type="table", text="no")  # type: ignore[arg-type]


def test_narrative_document_blocks() -> None:
    doc = NarrativeDocument(
        blocks=[
            NarrativeBlock(type="heading", text="Summary"),
            NarrativeBlock(type="paragraph", text="Body."),
        ]
    )
    assert len(doc.blocks) == 2
    assert doc.blocks[0].type == "heading"


def test_result_chunk_exposes_structured_payload_fields() -> None:
    ref = DataReference(
        id=1,
        source="quant",
        label="Runway",
        value="6 mo",
    )
    fact = FactRow(id="f-runway", source="quant", label="Runway", value="6 mo")
    doc = NarrativeDocument(
        blocks=[NarrativeBlock(type="paragraph", text="OK")],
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
    assert dumped["document"] is not None
    assert len(dumped["document"]["blocks"]) == 1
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
