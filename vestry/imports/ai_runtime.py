"""Configured AI runtime for bounded, file-level CSV schema analysis."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Any, TypeVar

from vestry.config import settings
from vestry.imports.ai_mapping import (
    AsyncLLMJsonAdapter,
    CsvMappingResult,
    analyze_csv_mapping,
)
from vestry.imports.contracts import CsvImportRow
from vestry.imports.parser import CsvProfile, CsvSampleRow
from vestry.imports.semantic_analysis import (
    CsvSemanticBatchResult,
    analyze_csv_semantics,
)
from vestry.infrastructure.clients.llm import AsyncLLMClient

if TYPE_CHECKING:
    from vestry.imports.analysis import CsvImportAnalysisContext

_T = TypeVar("_T")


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


def build_csv_ai_schema_sample(
    profile: CsvProfile,
    *,
    max_rows: int,
    max_characters: int,
) -> tuple[CsvSampleRow, ...]:
    """Build one bounded, stratified sample for file-level schema analysis."""

    source = profile.sampled_rows
    if not source:
        return ()
    row_limit = max(1, min(max_rows, len(source)))
    if row_limit == 1:
        sample = [source[0]]
    else:
        last_index = len(source) - 1
        indexes = {
            sample_index * last_index // (row_limit - 1)
            for sample_index in range(row_limit)
        }
        sample = [source[index] for index in sorted(indexes)]

    def character_count(rows: list[CsvSampleRow]) -> int:
        return sum(
            sum(len(value) for value in row.values) + len(row.values) for row in rows
        )

    while len(sample) > 2 and character_count(sample) > max_characters:
        del sample[len(sample) // 2]
    return tuple(sample)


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
        sample = build_csv_ai_schema_sample(
            profile,
            max_rows=settings.csv_import_ai_chunk_max_rows,
            max_characters=settings.csv_import_ai_chunk_max_characters,
        )
        return await analyze_csv_mapping(
            profile,
            (sample,),
            _RetryingJsonAdapter(AsyncLLMJsonAdapter(client)),
            max_concurrency=1,
            clarification_answers=dict(
                prior_mapping.get("clarification_answers") or {}
            ),
        )
    finally:
        await client.close()


def _semantic_chunks(
    rows: tuple[CsvImportRow, ...],
    *,
    max_rows: int,
    max_characters: int,
) -> tuple[tuple[CsvImportRow, ...], ...]:
    chunks: list[tuple[CsvImportRow, ...]] = []
    current: list[CsvImportRow] = []
    characters = 0
    for row in rows:
        row_characters = len(
            json.dumps(
                {
                    "raw": row.raw_data,
                    "normalized": row.normalized_data,
                    "issues": row.issues,
                },
                ensure_ascii=False,
                default=str,
            )
        )
        if current and (
            len(current) >= max_rows
            or characters + row_characters > max_characters
        ):
            chunks.append(tuple(current))
            current = []
            characters = 0
        current.append(row)
        characters += row_characters
    if current:
        chunks.append(tuple(current))
    return tuple(chunks)


def _rate_limit_retry_delay(exception: Exception, attempt: int) -> float | None:
    response = getattr(exception, "response", None)
    if getattr(response, "status_code", None) != 429:
        return None

    exponential_delay = min(
        settings.csv_import_ai_rate_limit_base_delay_seconds * (2**attempt),
        settings.csv_import_ai_rate_limit_max_delay_seconds,
    )
    retry_after = None
    headers = getattr(response, "headers", None)
    if headers is not None:
        raw_retry_after = headers.get("Retry-After")
        try:
            retry_after = float(raw_retry_after)
        except (TypeError, ValueError):
            retry_after = None
    return max(exponential_delay, retry_after or 0.0)


async def _run_ai_with_retries(operation: Callable[[], Awaitable[_T]]) -> _T:
    transient_attempt = 0
    rate_limit_attempt = 0
    while True:
        try:
            return await operation()
        except Exception as exception:
            rate_limit_delay = _rate_limit_retry_delay(
                exception,
                rate_limit_attempt,
            )
            if rate_limit_delay is not None:
                rate_limit_attempt += 1
                if (
                    rate_limit_attempt
                    >= settings.csv_import_ai_rate_limit_max_attempts
                ):
                    raise
                await asyncio.sleep(rate_limit_delay)
                continue

            transient_attempt += 1
            if transient_attempt >= 3:
                raise
            await asyncio.sleep(0.25 * (2 ** (transient_attempt - 1)))


class _RetryingJsonAdapter:
    def __init__(self, delegate: AsyncLLMJsonAdapter) -> None:
        self._delegate = delegate

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        return await _run_ai_with_retries(
            lambda: self._delegate.complete_json(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_schema=response_schema,
            )
        )


async def analyze_csv_semantics_with_configured_ai(
    rows: tuple[CsvImportRow, ...],
    mapping: dict,
    context: CsvImportAnalysisContext,
) -> CsvSemanticBatchResult | None:
    """Deep-analyze every selected row in bounded GLM/provider batches."""

    if not rows or not settings.csv_import_ai_enabled:
        return None
    client = AsyncLLMClient()
    try:
        if not client.enabled:
            return None
        chunks = _semantic_chunks(
            rows,
            max_rows=settings.csv_import_semantic_chunk_max_rows,
            max_characters=settings.csv_import_semantic_chunk_max_characters,
        )
        adapter = AsyncLLMJsonAdapter(client, max_tokens=8192)
        review_round = int(mapping.get("semantic_review_round") or 2)
        account_names = {
            account.name for account in context.accounts
        }
        for candidate in mapping.get("ai_account_candidates", ()):
            if not isinstance(candidate, dict):
                continue
            for key in ("source_name", "suggested_name"):
                value = str(candidate.get(key) or "").strip()
                if value:
                    account_names.add(value)
        concurrency = (
            1 if client.provider == "glm" else settings.csv_import_ai_max_concurrency
        )
        semaphore = asyncio.Semaphore(concurrency)

        async def analyze_chunk(
            chunk: tuple[CsvImportRow, ...],
        ) -> CsvSemanticBatchResult:
            async with semaphore:
                try:
                    return await _run_ai_with_retries(
                        lambda: analyze_csv_semantics(
                            chunk,
                            adapter,
                            account_names=tuple(sorted(account_names)),
                            review_round=review_round,
                        )
                    )
                except Exception:
                    pass
                return CsvSemanticBatchResult(
                    decisions=(),
                    unresolved_row_numbers=tuple(row.row_number for row in chunk),
                )

        results = await asyncio.gather(*(analyze_chunk(chunk) for chunk in chunks))
        return CsvSemanticBatchResult(
            decisions=tuple(
                decision for result in results for decision in result.decisions
            ),
            unresolved_row_numbers=tuple(
                sorted(
                    row_number
                    for result in results
                    for row_number in result.unresolved_row_numbers
                )
            ),
        )
    finally:
        await client.close()


__all__ = [
    "analyze_csv_semantics_with_configured_ai",
    "analyze_csv_with_configured_ai",
    "build_csv_ai_chunks",
    "build_csv_ai_schema_sample",
]
