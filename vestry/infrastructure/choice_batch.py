"""Pack independent typed judgments within the provider input contract."""

from __future__ import annotations

from typing import Any

from vestry.infrastructure.clients.typesafe import (
    MAX_QUESTION_CONTEXT_BYTES,
    MAX_REQUEST_CONTEXT_BYTES,
    ChoiceQuestion,
    context_bytes,
)


def fits(state: dict[str, Any], questions: dict[str, ChoiceQuestion]) -> bool:
    sizes = [context_bytes(q.model_dump()) for q in questions.values()]
    size = context_bytes(state)
    return bool(sizes) and (
        size + max(sizes) <= MAX_QUESTION_CONTEXT_BYTES
        and size + sum(sizes) <= MAX_REQUEST_CONTEXT_BYTES
    )


def pack_choices(units, *, shared: dict[str, Any]):
    """Yield whole atomic units; oversized units are returned with fits=False.

    Each unit is (row mapping, question mapping). No candidate or field is
    truncated, and dependent transfer groups remain together.
    """
    rows: dict[str, Any] = {}
    questions: dict[str, ChoiceQuestion] = {}
    for unit_rows, unit_questions in units:
        if not unit_questions:
            continue
        merged_rows = {**rows, **unit_rows}
        merged_questions = {**questions, **unit_questions}
        if questions and not fits({**shared, "rows": merged_rows}, merged_questions):
            yield {**shared, "rows": rows}, questions
            rows, questions = {}, {}
        rows.update(unit_rows)
        questions.update(unit_questions)
    if questions:
        yield {**shared, "rows": rows}, questions
