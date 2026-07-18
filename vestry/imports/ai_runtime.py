"""Configured AI runtime for bounded, file-level CSV schema analysis."""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Any, TypeVar

from vestry.config import settings
from vestry.imports.ai_mapping import (
    AsyncLLMJsonAdapter,
    CsvMappingResult,
    analyze_csv_mapping,
)
from vestry.imports.contracts import CsvImportRow
from vestry.imports.normalization import decode_base64_json_metadata
from vestry.imports.parser import CsvProfile, CsvSampleRow
from vestry.imports.semantic_analysis import (
    CsvSemanticBatchResult,
    CsvSemanticClassification,
    analyze_csv_semantics,
)
from vestry.infrastructure.clients.llm import AsyncLLMClient

if TYPE_CHECKING:
    from vestry.imports.analysis import CsvImportAnalysisContext

_T = TypeVar("_T")
_MAX_SCHEMA_REPRESENTATIVE_ROWS = 24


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
    """Build a bounded sample that covers full-file structural variation."""

    source = profile.rows
    if not source:
        return ()
    row_limit = max(
        1,
        min(max_rows, _MAX_SCHEMA_REPRESENTATIVE_ROWS, len(source)),
    )

    def cell_shape(column_index: int, value: str) -> str:
        normalized = unicodedata.normalize("NFKC", value).strip()
        if not normalized:
            return "empty"
        column = profile.columns[column_index]
        if column.inferred_kind.value in {"integer", "decimal"}:
            if normalized.startswith(("-", "\N{MINUS SIGN}", "(")):
                return "number:negative"
            if re.search(r"[1-9]", normalized):
                return "number:positive"
            return "number:zero"
        if column.inferred_kind.value in {"date", "datetime"}:
            return column.inferred_kind.value
        if column.distinct_count <= 12:
            return f"value:{normalized.casefold()}"
        return f"{column.inferred_kind.value}:present"

    representatives: list[CsvSampleRow] = []
    seen_shapes: set[tuple[str, ...]] = set()
    for row in source:
        shape = tuple(
            cell_shape(index, row.values[index] if index < len(row.values) else "")
            for index in range(len(profile.columns))
        )
        if shape in seen_shapes:
            continue
        seen_shapes.add(shape)
        representatives.append(row)

    if source[-1] not in representatives:
        representatives.append(source[-1])
    if len(representatives) <= row_limit:
        sample = representatives
    elif row_limit == 1:
        sample = [representatives[0]]
    else:
        last_index = len(representatives) - 1
        indexes = {
            sample_index * last_index // (row_limit - 1)
            for sample_index in range(row_limit)
        }
        sample = [representatives[index] for index in sorted(indexes)]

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

    from vestry.runtime.model_routing import ModelSlot, open_llm, resolve

    binding = resolve(ModelSlot.CSV_IMPORT)
    if not binding.enabled:
        return None
    try:
        client, _binding = open_llm(ModelSlot.CSV_IMPORT)
    except RuntimeError:
        return None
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
    """Deep-analyze uncertain row patterns in bounded provider batches."""

    from vestry.runtime.model_routing import ModelSlot, open_llm, resolve

    binding = resolve(ModelSlot.CSV_IMPORT)
    if not rows or not binding.enabled:
        return None
    try:
        client, binding = open_llm(ModelSlot.CSV_IMPORT)
    except RuntimeError:
        return None
    try:
        if not client.enabled:
            return None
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

        async def analyze_rows(
            selected: tuple[CsvImportRow, ...],
        ) -> CsvSemanticBatchResult:
            chunks = _semantic_chunks(
                selected,
                max_rows=settings.csv_import_semantic_chunk_max_rows,
                max_characters=settings.csv_import_semantic_chunk_max_characters,
            )
            results = await asyncio.gather(
                *(analyze_chunk(chunk) for chunk in chunks)
            )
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

        groups: dict[tuple[object, ...], list[CsvImportRow]] = {}
        for row in rows:
            groups.setdefault(_semantic_equivalence_key(row), []).append(row)
        representatives = tuple(group[0] for group in groups.values())
        repeated_row_count = len(rows) - len(representatives)
        if repeated_row_count == 0:
            return await analyze_rows(rows)

        representative_result = await analyze_rows(representatives)
        representative_decisions = {
            decision.row_number: decision
            for decision in representative_result.decisions
        }
        unresolved = set(representative_result.unresolved_row_numbers)
        decisions = []
        deferred: list[CsvImportRow] = []
        expanded_row_count = 0
        safely_repeatable = {
            CsvSemanticClassification.EXPENSE,
            CsvSemanticClassification.INCOME,
        }
        for group in groups.values():
            representative = group[0]
            decision = representative_decisions.get(representative.row_number)
            if decision is None:
                unresolved.update(row.row_number for row in group)
                continue
            decisions.append(decision)
            if len(group) == 1:
                continue
            if (
                decision.classification in safely_repeatable
                and not decision.related_row_numbers
            ):
                decisions.extend(
                    decision.model_copy(update={"row_number": row.row_number})
                    for row in group[1:]
                )
                expanded_row_count += len(group) - 1
            else:
                deferred.extend(group[1:])

        if deferred:
            deferred_result = await analyze_rows(tuple(deferred))
            decisions.extend(deferred_result.decisions)
            unresolved.update(deferred_result.unresolved_row_numbers)

        compression_runs = list(mapping.get("semantic_compression_runs") or ())
        compression_runs.append(
            {
                "review_round": review_round,
                "input_rows": len(rows),
                "representative_rows": len(representatives),
                "algorithmically_expanded_rows": expanded_row_count,
                "ai_reviewed_rows": len(representatives) + len(deferred),
            }
        )
        mapping["semantic_compression_runs"] = compression_runs[-2:]
        return CsvSemanticBatchResult(
            decisions=tuple(sorted(decisions, key=lambda item: item.row_number)),
            unresolved_row_numbers=tuple(sorted(unresolved)),
        )
    finally:
        await client.close()


def _semantic_equivalence_key(row: CsvImportRow) -> tuple[object, ...]:
    """Group only rows whose semantic decision can be safely reused."""

    if row.issues or row.duplicate is not None:
        return ("row", row.row_number)
    if row.normalized_data.get("external_id"):
        return ("row", row.row_number)
    if any(
        decode_base64_json_metadata(str(value or "").strip()) is not None
        for value in row.raw_data.values()
    ):
        return ("row", row.row_number)
    description = unicodedata.normalize(
        "NFKC",
        str(row.normalized_data.get("description") or ""),
    ).strip().casefold()
    account = row.normalized_data.get("account")
    account_key = (
        str(account.get("id") or account.get("proposal_key") or account.get("name"))
        if isinstance(account, Mapping)
        else ""
    )
    return (
        "repeatable",
        description,
        str(row.normalized_data.get("transaction_type") or ""),
        str(row.normalized_data.get("currency") or ""),
        account_key,
    )


__all__ = [
    "analyze_csv_semantics_with_configured_ai",
    "analyze_csv_with_configured_ai",
    "build_csv_ai_chunks",
    "build_csv_ai_schema_sample",
]
