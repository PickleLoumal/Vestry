"""Classify transaction batches with source identities and reusable judgments."""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Literal
from weakref import WeakValueDictionary

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.analysis_runtime import analysis_session_scope_id
from vestry.application.services.ledger_commands.contracts import TransactionSourceRow
from vestry.application.services.transaction_artifact import (
    apply_classification,
    apply_resolutions,
    transaction_items_hash,
)
from vestry.application.services.transaction_artifact import (
    read_transaction_items as read_items,
)
from vestry.application.services.transaction_batch_classification import (
    VERSION,
    classify_batch,
)
from vestry.application.services.transaction_import_candidates import (
    ImportMatch,
    match_import_items,
)
from vestry.application.services.transaction_provenance import (
    normalize_transaction_provenance,
)
from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.infrastructure.clients.typesafe import TypeSafeClient
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.orchestrator.tool_result_store import FileToolResultStore
from vestry.runtime.model_routing import ModelSlot, open_llm, resolve_binding


class ArtifactRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace_id: str = Field(min_length=1)
    execution_id: str = Field(min_length=1)
    artifact_id: str = Field(min_length=1)


class BatchResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[int] = Field(min_length=1)
    category_id: str | None = None
    tags: list[str] | None = None


class BatchArguments(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "oneOf": [
                {"required": ["rows"], "properties": {"rows": {"type": "array"}}},
                {
                    "required": ["items_artifact"],
                    "properties": {"items_artifact": {"type": "object"}},
                },
            ]
        },
    )
    rows: list[TransactionSourceRow] | None = Field(
        default=None,
        min_length=1,
        description="Normalized transactions. Supply rows or items_artifact.",
    )
    items_artifact: ArtifactRef | None = None
    resolutions: list[BatchResolution] = Field(default_factory=list)
    classification_ref: str | None = None
    limit: int | None = Field(default=None, ge=1)
    exclude_rows: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def one_input(self):
        if (self.rows is None) == (self.items_artifact is None):
            raise ValueError("Supply exactly one of rows or items_artifact")
        return self

    async def load_items(self, workspace, scope):
        if self.rows is not None:
            return [
                normalize_transaction_provenance(
                    row.model_dump(mode="json", by_alias=True, exclude_unset=True)
                )
                for row in self.rows
            ]
        return await asyncio.to_thread(
            read_items, workspace, self.items_artifact.model_dump(), scope
        )


class BatchSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[int]
    category_id: str | None
    tags: list[str]


class BatchUnresolved(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[int]
    fields: list[str]
    reasons: dict[str, str] = Field(default_factory=dict)
    context: dict = Field(default_factory=dict)


class BatchResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["classified", "needs_review", "interrupted"]
    row_count: int
    suggestions: list[BatchSuggestion]
    unresolved: list[BatchUnresolved]
    reasons: list[str]
    usage: dict[str, int]
    reused: bool = False
    reused_judgments: int = 0
    input_sha256: str | None = None
    classification_ref: str | None = None
    judgments_ref: str | None = None
    suggested_rows: int = 0
    resolutions: list[dict] = Field(default_factory=list)
    limit: int | None = None
    selected_rows: list[int] = Field(default_factory=list)
    excluded_rows: list[int] = Field(default_factory=list)
    matches: list[ImportMatch] = Field(default_factory=list)


def build_batch_classifier(workspace, market_data_provider, *, store=None):
    store = store or FileToolResultStore()
    # Registry-owned single flight. Durable tool-result checkpoints also prevent
    # replay after a restart from issuing the same paid request again.
    locks = WeakValueDictionary()

    async def classify(arguments, *, session_id=None, actor=None, **_kwargs):
        if not actor or not session_id:
            raise ValueError("Batch classification requires actor and session")
        args = BatchArguments.model_validate(arguments)
        scope = analysis_session_scope_id(owner_id=actor, session_id=session_id)
        items = await args.load_items(workspace, scope)
        original_hash = transaction_items_hash(items)
        if args.resolutions and not args.classification_ref:
            raise ValueError("User resolutions require the returned classification_ref")
        if args.classification_ref:
            prior = store.fetch(
                session_id=session_id, reference_id=args.classification_ref, view="full"
            )["value"]
            if args.limit is None:
                args.limit = prior.get("limit")
            items = apply_classification(items, prior, select_rows=False)
        resolutions = [r.model_dump(exclude_none=True) for r in args.resolutions]
        items = apply_resolutions(items, resolutions)
        for index, item in enumerate(items, 1):
            if (
                not isinstance(item, dict)
                or item.get("type") not in {"expense", "income", "transfer"}
                or not isinstance(item.get("description"), str)
                or not item["description"].strip()
            ):
                raise ValueError(f"Row {index}: resolved type and description required")
        repository = LedgerTransactionRepository(
            market_data_provider=market_data_provider,
            owner_user_id=actor,
        )
        categories = await repository.get_categories()
        matches = await match_import_items(items, repository)
        excluded = set(args.exclude_rows)
        excluded.update(
            m.row for m in matches if m.kind in {"imported", "repeated_source"}
        )
        selected = [i for i in range(1, len(items) + 1) if i not in excluded]
        if args.limit is not None:
            selected = selected[: args.limit]
        candidate_items = [items[i - 1] for i in selected]
        jev_binding = resolve_binding(ModelSlot.TRANSACTION_DEFAULTS)
        fallback_binding = resolve_binding(ModelSlot.CSV_IMPORT)
        key = hashlib.sha256(
            json.dumps(
                {
                    "version": VERSION,
                    "scope": scope,
                    "items": items,
                    "original_sha256": original_hash,
                    "resolutions": resolutions,
                    "selected_rows": selected,
                    "matches": [m.model_dump() for m in matches],
                    "categories": categories,
                    "jev": (jev_binding.model, jev_binding.enabled),
                    "fallback": (
                        fallback_binding.provider,
                        fallback_binding.model,
                        fallback_binding.enabled,
                    ),
                },
                sort_keys=True,
                default=str,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        ref = "tr_" + key
        # Serialize one actor/session journal, including distinct edited artifacts.
        lock = locks.setdefault(scope, asyncio.Lock())
        journal_ref = (
            "tr_judgments_" + hashlib.sha256((VERSION + scope).encode()).hexdigest()
        )

        def public_result(value, *, reused=False):
            result = BatchResult.model_validate(value).model_dump()
            result.update(
                reused=reused,
                classification_ref=ref,
            )
            return result

        async with lock:
            try:
                cached = store.fetch(
                    session_id=session_id, reference_id=ref, view="full"
                )["value"]
                return public_result(cached, reused=True)
            except KeyError:
                pass
            try:
                judgments = store.fetch(
                    session_id=session_id, reference_id=journal_ref, view="full"
                )["value"]
            except KeyError:
                judgments = {}

            def checkpoint(value):
                store.persist(
                    session_id=session_id,
                    call_id=journal_ref,
                    tool_name="transaction.classification",
                    output=value,
                    summary="Reusable classification judgments",
                    reference_kind="json_ref",
                    fetch_tool_name="tool_result_fetch",
                    reference_id=journal_ref,
                )

            pending = {
                "status": "interrupted",
                "row_count": len(items),
                "matches": [m.model_dump() for m in matches],
                "input_sha256": original_hash,
                "selected_rows": selected,
                "excluded_rows": sorted(excluded),
                "limit": args.limit,
                "suggestions": [],
                "unresolved": [
                    {
                        "rows": list(range(1, len(items) + 1)),
                        "fields": ["classification"],
                    }
                ],
                "reasons": ["prior_attempt_incomplete"],
                "usage": {},
            }

            def save(value):
                store.persist(
                    session_id=session_id,
                    call_id=ref,
                    tool_name="transaction.classification",
                    output=value,
                    summary="Batch classification",
                    reference_kind="json_ref",
                    fetch_tool_name="tool_result_fetch",
                    reference_id=ref,
                )

            save(pending)
            fallback = None
            jev = TypeSafeClient(timeout=30)
            try:
                # Only the native bounded-attempt provider is eligible. No hidden
                # provider switch when the actor selected a different fallback.
                if fallback_binding.enabled and fallback_binding.provider == "deepseek":
                    try:
                        fallback, _ = open_llm(ModelSlot.CSV_IMPORT, timeout=30)
                        if not fallback.enabled:
                            await fallback.close()
                            fallback = None
                    except RuntimeError:
                        fallback = None
                result = await classify_batch(
                    candidate_items,
                    categories,
                    jev=jev if jev_binding.enabled else None,
                    model=jev_binding.model,
                    fallback=fallback,
                    fallback_model=fallback_binding.model if fallback else None,
                    judgments=judgments,
                    checkpoint=checkpoint,
                )
                # Probabilities stay in one durable reference, not every model turn.
                result.pop("judgments", None)
                for group in result["suggestions"] + result["unresolved"]:
                    group["rows"] = [selected[index - 1] for index in group["rows"]]
                result.update(
                    row_count=len(items),
                    limit=args.limit,
                    selected_rows=selected,
                    excluded_rows=sorted(excluded),
                    matches=[m.model_dump() for m in matches],
                    input_sha256=original_hash,
                    resolutions=resolutions,
                    classification_ref=ref,
                    judgments_ref=journal_ref,
                    suggested_rows=len(
                        {
                            row
                            for group in result["suggestions"]
                            for row in group["rows"]
                        }
                    ),
                )
                conflicts = [
                    m.row
                    for m in matches
                    if m.kind == "source_conflict" and m.row in selected
                ]
                if conflicts:
                    result["status"] = "needs_review"
                    result["unresolved"].append(
                        {
                            "rows": conflicts,
                            "fields": ["sources"],
                            "reasons": {
                                "sources": (
                                    "source identities refer to different occurrences"
                                )
                            },
                        }
                    )
                for group in result["unresolved"]:
                    sample = items[group["rows"][0] - 1]
                    notes = str(sample.get("notes") or "")
                    group["context"] = {
                        "description": sample["description"],
                        "type": sample["type"],
                        "notes": notes[:500],
                        "notes_truncated": len(notes) > 500,
                    }
                result = BatchResult.model_validate(result).model_dump()
                save(result)
                return public_result(result)
            finally:
                await jev.aclose()
                if fallback is not None:
                    await fallback.close()

    async def handler(arguments, *, session_id=None, actor=None, **kwargs):
        with ai_usage_scope(
            user_id=actor,
            session_id=session_id,
            scenario="transaction_batch_classification",
        ):
            return await classify(
                arguments, session_id=session_id, actor=actor, **kwargs
            )

    return handler
