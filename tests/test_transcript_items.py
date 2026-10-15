from __future__ import annotations

import pytest
from pydantic import ValidationError

from vestry.attribution.contracts import (
    AnswerDocument,
    ArtifactRefBlock,
    AttributionGraphSnapshot,
    CodeBlock,
    ParagraphBlock,
    ProposalRefBlock,
    TableBlock,
    TableCell,
    TextInline,
)
from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    ModelFunctionCallItem,
    ModelFunctionCallOutputItem,
    ModelResponseItem,
    ModelWebSearchCallItem,
    contextual_user_message,
    is_contextual_user_message,
    model_visible_answer_text,
    provider_input_from_response_items,
    response_item_from_function_call,
    response_item_from_function_call_output,
    response_item_from_message,
    response_item_from_web_search_call,
)


def test_model_visible_answer_preserves_canonical_gfm_table_structure() -> None:
    def cell(cell_id: str, text: str) -> TableCell:
        return TableCell(
            cell_id=cell_id,
            inlines=(TextInline(node_id=f"node-{cell_id}", text=text),),
        )

    document = AnswerDocument.create(
        document_id="document-table",
        revision=1,
        visibility="user",
        blocks=(
            TableBlock(
                block_id="table-1",
                header=(cell("category", "类别"), cell("amount", "金额")),
                rows=(
                    (cell("dining", "餐饮"), cell("dining-amount", "HKD 500")),
                    (cell("housing", "住房"), cell("housing-amount", "HKD 5,200")),
                ),
            ),
        ),
        plain_text="类别\n金额\n餐饮\nHKD 500\n住房\nHKD 5,200",
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id="graph-table",
        run_id="run-table",
        session_id="session-table",
        document_id=document.document_id,
        revision=document.revision,
    )

    assert model_visible_answer_text(document, attribution) == (
        "| 类别 | 金额 |\n| --- | --- |\n| 餐饮 | HKD 500 |\n| 住房 | HKD 5,200 |"
    )


def test_model_visible_answer_preserves_inline_code_and_nested_fences() -> None:
    document = AnswerDocument.create(
        document_id="document-code",
        revision=1,
        visibility="user",
        blocks=(
            ParagraphBlock(
                block_id="paragraph-code",
                inlines=(
                    TextInline(
                        node_id="inline-code",
                        text=r"path\to ``value`` *raw*",
                        marks=("code",),
                    ),
                ),
            ),
            CodeBlock(
                block_id="block-code",
                language="text",
                value="alpha\n```\nbeta\n~~~\ngamma",
            ),
        ),
        plain_text="fallback must not be used",
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id="graph-code",
        run_id="run-code",
        session_id="session-code",
        document_id=document.document_id,
        revision=document.revision,
    )

    assert model_visible_answer_text(document, attribution) == (
        "```path\\to ``value`` *raw*```\n\n````text\nalpha\n```\nbeta\n~~~\ngamma\n````"
    )


def test_model_visible_answer_preserves_inline_code_inside_tables() -> None:
    document = AnswerDocument.create(
        document_id="document-table-code",
        revision=1,
        visibility="user",
        blocks=(
            TableBlock(
                block_id="table-code",
                header=(
                    TableCell(
                        cell_id="code-cell",
                        inlines=(
                            TextInline(
                                node_id="code-value",
                                text=r"path\|name",
                                marks=("code",),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        plain_text="fallback must not be used",
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id="graph-table-code",
        run_id="run-table-code",
        session_id="session-table-code",
        document_id=document.document_id,
        revision=document.revision,
    )

    assert model_visible_answer_text(document, attribution) == (
        "| `path\\\\|name` |\n| --- |"
    )


@pytest.mark.parametrize(
    "source",
    [
        "runtime_evidence_update",
        "runtime_progress_closeout",
        "runtime_final_answer_recovery",
        "runtime_discovered_tools",
    ],
)
def test_contextual_user_message_round_trips_any_codex_source(source: str) -> None:
    item = contextual_user_message(source=source, content="runtime context")

    assert is_contextual_user_message(item) is True


@pytest.mark.parametrize("source", ["", "Runtime", "runtime-tools", "_runtime"])
def test_contextual_user_message_rejects_non_codex_sources(source: str) -> None:
    with pytest.raises(ValueError):
        contextual_user_message(source=source, content="runtime context")


def test_contextual_classifier_rejects_spoofed_or_unclosed_messages() -> None:
    assert not is_contextual_user_message(
        {
            "role": "user",
            "content": (
                '<codex_internal_context source="Runtime">\n'
                "x\n</codex_internal_context>"
            ),
        }
    )
    assert not is_contextual_user_message(
        {"role": "user", "content": '<codex_internal_context source="runtime">\nx'}
    )
    assert is_contextual_user_message(
        {
            "role": "user",
            "content": (
                '<codex_internal_context source="runtime">x</codex_internal_context>'
            ),
        }
    )


def test_response_item_from_message_builds_strict_model_message() -> None:
    item = response_item_from_message(
        role="user",
        content="那我最近有点财务焦虑怎么办",
        run_id="run-1",
    )

    assert item == ModelResponseItem(
        role="user",
        content="那我最近有点财务焦虑怎么办",
        run_id="run-1",
    )
    assert item.model_dump(mode="json", exclude_none=True) == {
        "type": "message",
        "role": "user",
        "content": "那我最近有点财务焦虑怎么办",
        "run_id": "run-1",
    }


def test_typed_response_items_preserve_phase_call_identity_and_provider_order() -> None:
    items = [
        response_item_from_message(
            role="assistant",
            content="I'll match the recent transaction.",
            run_id="run-1",
            response_id="resp-1",
            phase="commentary",
            item_id="msg-1",
            output_index=0,
        ),
        response_item_from_function_call(
            call_id="call-1",
            wire_tool_name="use_tool",
            effective_tool_name="transaction_match",
            tool_ref="transaction_match@2",
            arguments='{"amount":128}',
            run_id="run-1",
            response_id="resp-1",
            item_id="fc-1",
            output_index=1,
            provider_turn=0,
        ),
        response_item_from_function_call_output(
            call_id="call-1",
            output='{"matched":true}',
            run_id="run-1",
            response_id="resp-1",
            item_id="fco-1",
            output_index=1,
            provider_turn=0,
        ),
    ]

    assert isinstance(items[1], ModelFunctionCallItem)
    assert items[1].wire_tool_name == "use_tool"
    assert items[1].effective_tool_name == "transaction_match"
    assert items[1].tool_ref == "transaction_match@2"
    assert isinstance(items[2], ModelFunctionCallOutputItem)
    assert provider_input_from_response_items(items) == [
        {
            "type": "message",
            "role": "assistant",
            "content": "I'll match the recent transaction.",
            "phase": "commentary",
        },
        {
            "type": "function_call",
            "call_id": "call-1",
            "name": "use_tool",
            "arguments": '{"amount":128}',
        },
        {
            "type": "function_call_output",
            "call_id": "call-1",
            "output": '{"matched":true}',
        },
    ]


def test_web_search_call_round_trips_lossless_provider_input() -> None:
    item = response_item_from_web_search_call(
        item_id="ws-1",
        status="completed",
        action={
            "type": "search",
            "query": "Hong Kong market outlook",
            "sources": [{"url": "https://example.com/market", "title": "Market"}],
        },
        run_id="run-1",
        response_id="resp-1",
        output_index=2,
        provider_turn=0,
    )

    assert isinstance(item, ModelWebSearchCallItem)
    assert provider_input_from_response_items([item]) == [
        {
            "type": "web_search_call",
            "id": "ws-1",
            "status": "completed",
            "action": {
                "type": "search",
                "query": "Hong Kong market outlook",
                "sources": [{"url": "https://example.com/market", "title": "Market"}],
            },
        }
    ]
    assert ModelWebSearchCallItem.model_validate(item.model_dump(mode="json")) == item


def test_context_checkpoint_round_trips_replacement_history() -> None:
    replacement = [
        response_item_from_message(role="user", content="u2", run_id="r2"),
        response_item_from_message(
            role="assistant",
            content="summary",
            run_id="compact-r",
        ),
    ]

    checkpoint = ContextCheckpointItem(
        message="Summary of earlier conversation.",
        replacement_history=replacement,
        original_item_count=10,
        reason="token_budget",
        trigger="auto",
        created_for_run_id="run-compact",
    )

    dumped = checkpoint.model_dump(mode="json", exclude_none=True)
    assert dumped["type"] == "context_checkpoint"
    assert dumped["replacement_history"] == [
        {"type": "message", "role": "user", "content": "u2", "run_id": "r2"},
        {
            "type": "message",
            "role": "assistant",
            "content": "summary",
            "run_id": "compact-r",
        },
    ]
    assert ContextCheckpointItem.model_validate(dumped) == checkpoint


def test_response_items_reject_unknown_fields_and_roles() -> None:
    with pytest.raises(ValidationError):
        ModelResponseItem(role="tool", content="x")

    with pytest.raises(ValidationError):
        ModelResponseItem(role="user", content="x", unexpected=True)


def test_model_visible_cards_keep_one_anchor_grammar_and_original_position():
    document = AnswerDocument.create(
        document_id="card-context",
        revision=1,
        visibility="user",
        blocks=(
            ParagraphBlock(
                block_id="before",
                inlines=(TextInline(node_id="before-text", text="Before"),),
            ),
            ProposalRefBlock(block_id="proposal", group_id="grp-current"),
            ArtifactRefBlock(block_id="artifact", artifact_id="chart-current"),
            ParagraphBlock(
                block_id="after",
                inlines=(TextInline(node_id="after-text", text="After"),),
            ),
        ),
        plain_text="Before After",
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id="card-graph",
        run_id="card-run",
        session_id="card-session",
        document_id=document.document_id,
        revision=document.revision,
    )
    assert model_visible_answer_text(document, attribution) == (
        "Before\n\n[proposal:grp-current]\n\n[artifact:chart-current]\n\nAfter"
    )


def test_claim_citation_projection_uses_utf8_before_markdown_escaping() -> None:
    from vestry.runtime.transcript_items import _blocks_markdown

    first = "中文😀 A|B"
    text = first + "; 末段"
    blocks = (
        TableBlock(
            block_id="table",
            header=(
                TableCell(
                    cell_id="header", inlines=(TextInline(node_id="h", text="Header"),)
                ),
            ),
            rows=(
                (
                    TableCell(
                        cell_id="cell",
                        inlines=(
                            TextInline(node_id="leaf", text=text, marks=("strong",)),
                        ),
                    ),
                ),
            ),
        ),
    )
    positions = {
        ("table", "cell"): {
            "leaf": {
                len(first.encode("utf-8")): ("v1",),
                len(text.encode("utf-8")): ("v2",),
            }
        }
    }
    rendered = _blocks_markdown(blocks, {}, claim_references=positions)
    assert (
        rendered
        == "| Header |\n| --- |\n| **中文😀 A\\|B**[cite:v1]**; 末段**[cite:v2] |"
    )
    assert blocks[0].rows[0][0].inlines[0].text == text
    assert (
        _blocks_markdown(blocks, {})
        == "| Header |\n| --- |\n| **中文😀 A\\|B; 末段** |"
    )
    # A correct leaf ID alone must not attach a reference in another cell.
    assert _blocks_markdown(
        blocks,
        {},
        claim_references={("table", "wrong-cell"): positions[("table", "cell")]},
    ) == _blocks_markdown(blocks, {})


def test_claim_citation_split_keeps_emphasis_valid_around_whitespace() -> None:
    from vestry.runtime.transcript_items import _blocks_markdown

    blocks = (
        ParagraphBlock(
            block_id="paragraph",
            inlines=(
                TextInline(node_id="leaf", text="First; second", marks=("strong",)),
            ),
        ),
    )
    rendered = _blocks_markdown(
        blocks,
        {},
        claim_references={
            ("paragraph", "paragraph"): {"leaf": {len(b"First;"): ("v1",)}}
        },
    )
    assert rendered == "**First;**[cite:v1] **second**"


@pytest.mark.parametrize("offset", [1, 99])
def test_claim_citation_invalid_utf8_endpoint_cannot_bind_other_text(
    offset: int,
) -> None:
    from vestry.runtime.transcript_items import _blocks_markdown

    blocks = (
        ParagraphBlock(
            block_id="paragraph", inlines=(TextInline(node_id="leaf", text="中文"),)
        ),
    )
    with pytest.raises(ValueError):
        _blocks_markdown(
            blocks,
            {},
            claim_references={("paragraph", "paragraph"): {"leaf": {offset: ("v1",)}}},
        )


def test_claim_citation_inside_link_label_keeps_original_href_and_marks() -> None:
    from vestry.attribution.contracts import LinkInline
    from vestry.runtime.transcript_items import _blocks_markdown

    blocks = (
        ParagraphBlock(
            block_id="p",
            inlines=(
                LinkInline(
                    node_id="link",
                    text="中文😀; followup",
                    href="https://example.com/source",
                    marks=("strong",),
                ),
            ),
        ),
    )
    rendered = _blocks_markdown(
        blocks,
        {},
        claim_references={
            ("p", "p"): {"link": {len("中文😀;".encode()): ("v1",)}}
        },
    )
    assert (
        rendered
        == "**[中文😀;](https://example.com/source)**[cite:v1]**[ followup](https://example.com/source)**"
    )
    assert blocks[0].inlines[0].text == "中文😀; followup"
