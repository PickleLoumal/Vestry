from __future__ import annotations

import json
from pathlib import Path

import pytest
from markdown_it import MarkdownIt

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import AttributedAnswer
from vestry.attribution.run import AttributionRun

CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "cjk_emphasis.json").read_text()
)


def _strong_text(value: object) -> str:
    if isinstance(value, dict):
        if "strong" in value.get("marks", ()):
            return value.get("text", "")
        return "".join(_strong_text(child) for child in value.values())
    if isinstance(value, list):
        return "".join(_strong_text(child) for child in value)
    return ""


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_cjk_emphasis_survives_canonical_compilation_and_serialization(case):
    run = AttributionRun.open(run_id="cjk-emphasis", session_id="cjk-session")
    answer = AnswerAttributor.compile(
        raw_markdown=case["markdown"], evidence=run.freeze()
    )
    restored = AttributedAnswer.model_validate_json(answer.model_dump_json())
    assert _strong_text(restored.document.model_dump(mode="json")) == case["strong"]
    if literal := case.get("literal"):
        assert literal in restored.document.plain_text


def test_answer_dialect_does_not_mutate_other_markdown_parsers():
    markdown = "**结论。**接着分析。"
    baseline = MarkdownIt("commonmark").render(markdown)
    AnswerAttributor.compile(
        raw_markdown=markdown,
        evidence=AttributionRun.open(run_id="cjk", session_id="cjk").freeze(),
    )
    assert MarkdownIt("commonmark").render(markdown) == baseline
    assert "<strong>" not in baseline
