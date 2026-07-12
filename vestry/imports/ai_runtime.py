"""Configured AI runtime for complete, chunked CSV mapping analysis."""

from __future__ import annotations

from vestry.config import settings
from vestry.imports.ai_mapping import (
    AsyncLLMJsonAdapter,
    CsvMappingResult,
    analyze_csv_mapping,
)
from vestry.imports.parser import CsvProfile, CsvSampleRow
from vestry.infrastructure.clients.llm import AsyncLLMClient


def build_csv_ai_chunks(
    profile: CsvProfile,
    *,
    max_rows: int,
    max_characters: int,
) -> tuple[tuple[CsvSampleRow, ...], ...]:
    """Partition every parsed row without sampling or dropping financial data."""

    chunks: list[tuple[CsvSampleRow, ...]] = []
    current: list[CsvSampleRow] = []
    current_characters = 0
    for row in profile.rows:
        row_characters = sum(len(value) for value in row.values) + len(row.values)
        if current and (
            len(current) >= max_rows
            or current_characters + row_characters > max_characters
        ):
            chunks.append(tuple(current))
            current = []
            current_characters = 0
        current.append(row)
        current_characters += row_characters
    if current:
        chunks.append(tuple(current))
    return tuple(chunks)


async def analyze_csv_with_configured_ai(
    profile: CsvProfile,
    prior_mapping: dict,
) -> CsvMappingResult | None:
    """Return no AI result when disabled or when no provider is configured."""

    if not settings.csv_import_ai_enabled:
        return None
    client = AsyncLLMClient()
    try:
        if not client.enabled:
            return None
        chunks = build_csv_ai_chunks(
            profile,
            max_rows=settings.csv_import_ai_chunk_max_rows,
            max_characters=settings.csv_import_ai_chunk_max_characters,
        )
        return await analyze_csv_mapping(
            profile,
            chunks,
            AsyncLLMJsonAdapter(client),
            max_concurrency=settings.csv_import_ai_max_concurrency,
            clarification_answers=dict(
                prior_mapping.get("clarification_answers") or {}
            ),
        )
    finally:
        await client.close()


__all__ = ["analyze_csv_with_configured_ai", "build_csv_ai_chunks"]
