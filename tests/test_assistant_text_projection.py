import json

import pytest

from vestry.memories.citations import split_citation, visible_stream_text
from vestry.runtime.loop.assistant_text import AssistantTextProjection


@pytest.mark.parametrize("width", [1, 2, 7, 64])
@pytest.mark.parametrize("structured", [False, True])
def test_incremental_text_preserves_unicode_escapes_and_citations(width, structured):
    text = (
        '## 中文 😀\nquote " and slash \\ <not-a-marker>\n'
        "<oai-mem-citation><citation_entries>a.md:1-2|note=[used]</citation_entries>"
        "<rollout_ids>abc</rollout_ids></oai-mem-citation>\nDone"
    )
    raw = (
        json.dumps(
            {"other": {"markdown": "must not appear"}, "markdown": text, "claims": []},
            ensure_ascii=True,
        )
        if structured
        else text
    )
    projection = AssistantTextProjection(structured=structured, control_integrity=True)
    emitted = [projection.append(raw[i : i + width]) for i in range(0, len(raw), width)]
    emitted.append(projection.append("", final=True))
    expected, citation = split_citation(text)
    assert "".join(emitted) == expected
    assert projection.text == expected
    assert projection.authored_text == text
    assert projection.raw_text == raw
    assert projection.memory_citation == citation


@pytest.mark.parametrize(
    "text",
    [
        "plain markdown",
        "  ## Heading",
        "<oai-mem",
        "before<oai-mem-citation>unfinished",
    ],
)
def test_plain_fallback_and_incomplete_citation_match_existing_contract(text):
    projection = AssistantTextProjection(structured=True, control_integrity=False)
    emitted = "".join(projection.append(c) for c in text)
    emitted += projection.append("", final=True)
    assert emitted == visible_stream_text(text, completed=True)


@pytest.mark.parametrize(
    "marker", ["<|dsml|tool_call>", "<commit_begin>", "＜｜ＤＳＭＬ｜tool"]  # noqa: RUF001
)
def test_control_marker_split_across_every_character_is_rejected(marker):
    projection = AssistantTextProjection(structured=False, control_integrity=True)
    emitted = "".join(projection.append(c) for c in "prose " + marker)
    assert projection.control_artifact
    assert projection.text == ""
    assert "<|dsml|" not in emitted
    assert "<commit_begin>" not in emitted


def test_json_decoder_consumes_only_new_input_and_does_not_materialize_prefix(
    monkeypatch,
):
    raw = json.dumps({"markdown": "x" * 100_000, "claims": []})
    projection = AssistantTextProjection(structured=True, control_integrity=True)
    consumed = 0
    original = projection.json.push

    def counted(chunk):
        nonlocal consumed
        consumed += len(chunk)
        return original(chunk)

    monkeypatch.setattr(projection.json, "push", counted)
    for i in range(0, len(raw), 16):
        projection.append(raw[i : i + 16])
        assert projection._raw is None
        assert projection._authored is None
        assert projection._visible is None
    projection.append("", final=True)
    assert consumed == len(raw)
    assert projection.text == "x" * 100_000


def test_loop_state_reuses_typed_history_until_serialization():
    from vestry.runtime.loop_state import ResponsesLoopState
    from vestry.runtime.transcript_items import response_item_from_message

    item = response_item_from_message(role="assistant", content="accepted")
    state = ResponsesLoopState.create(response_items=(item,))
    assert state.response_items[0] is item
    payload = state.to_payload()
    assert payload["response_items"] == [
        {"type": "message", "role": "assistant", "content": "accepted"}
    ]
    restored = ResponsesLoopState.from_payload(payload)
    assert restored.response_items == state.response_items
