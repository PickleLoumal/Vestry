from __future__ import annotations

from vestry.application.services.reference_parser import ReferenceStreamParser


def test_reference_stream_parser_handles_split_markers_and_plain_text() -> None:
    parser = ReferenceStreamParser(known_fact_ids={"q_001", "q_002"})

    first = parser.feed("Net worth is [re")
    second = parser.feed("f:q_001] and burn is [ref:q_002].")
    final = parser.finish()

    assert first == [{"type": "text", "text": "Net worth is "}]
    assert second == [
        {"type": "ref", "fact_id": "q_001"},
        {"type": "text", "text": " and burn is "},
        {"type": "ref", "fact_id": "q_002"},
        {"type": "text", "text": "."},
    ]
    assert final == []


def test_reference_stream_parser_falls_back_to_text_for_unknown_or_invalid_markers() -> None:
    parser = ReferenceStreamParser(known_fact_ids={"q_001"})

    parts = parser.feed("Use [ref:q_999] but keep [refoops] literal.")
    parts += parser.finish()

    assert parts == [
        {"type": "text", "text": "Use [ref:q_999] but keep [refoops] literal."},
    ]
