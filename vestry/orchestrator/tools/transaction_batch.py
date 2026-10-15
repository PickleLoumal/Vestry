"""Artifact-backed batch suggestions on the ordinary transaction proposal path."""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Literal
from weakref import WeakValueDictionary

from pydantic import BaseModel, ConfigDict, Field

from vestry.analysis_runtime import analysis_session_scope_id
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
from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.infrastructure.clients.typesafe import TypeSafeClient
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.orchestrator.tool_contract import (
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolResultSpec,
)
from vestry.orchestrator.tool_result_store import FileToolResultStore
from vestry.orchestrator.tool_runtime_context import get_active_tool_invocation_context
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
    model_config = ConfigDict(extra="forbid")
    items_artifact: ArtifactRef
    resolutions: list[BatchResolution] = Field(default_factory=list)
    classification_ref: str | None = None
    limit: int | None = Field(default=None, ge=1)
    exclude_rows: list[int] = Field(default_factory=list)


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


def make_transaction_batch_tool(workspace, market_data_provider, *, store=None):
    store = store or FileToolResultStore()
    # Registry-owned single flight. Durable tool-result checkpoints also prevent
    # replay after a restart from issuing the same paid request again.
    locks = WeakValueDictionary()

    async def classify(arguments, *, session_id=None, actor=None, **_kwargs):
        invocation = get_active_tool_invocation_context()
        if invocation is not None:
            actor = invocation.actor_id or invocation.user_id
            session_id = invocation.session_id
        if not actor or not session_id:
            raise ValueError("Batch classification requires actor and session")
        args = BatchArguments.model_validate(arguments)
        scope = analysis_session_scope_id(owner_id=actor, session_id=session_id)
        items = await asyncio.to_thread(
            read_items, workspace, args.items_artifact.model_dump(), scope
        )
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
            ledger_id=invocation.ledger_id if invocation else None,
        )
        categories = await repository.get_categories()
        matches = match_import_items(items, await repository.import_source_snapshot())
        excluded = set(args.exclude_rows)
        excluded.update(m.row for m in matches if m.kind != "possible_duplicate")
        selected = [i for i in range(1, len(items) + 1) if i not in excluded]
        if args.limit is not None:
            selected = selected[: args.limit]
        candidate_items = [items[i - 1] for i in selected]
        if len(candidate_items) <= 100:
            raise ValueError(
                "Batch classification requires more than 100 selected transactions; "
                f"this request contains {len(candidate_items)}."
            )
        jev_binding = resolve_binding(ModelSlot.TRANSACTION_DEFAULTS)
        fallback_binding = resolve_binding(ModelSlot.CSV_IMPORT)
        key = hashlib.sha256(
            json.dumps(
                {
                    "version": VERSION,
                    "scope": scope,
                    "ledger_id": invocation.ledger_id if invocation else None,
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
                suggestions=[],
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
                    tool_name="bookkeeping_classify_batch",
                    output=value,
                    summary="Reusable classification judgments",
                    reference_kind="json_ref",
                    fetch_tool_name="tool_result_fetch",
                    reference_id=journal_ref,
                )

            pending = {
                "status": "interrupted",
                "row_count": len(items),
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
                    tool_name="bookkeeping_classify_batch",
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
        invocation = get_active_tool_invocation_context()
        with ai_usage_scope(
            user_id=(invocation.actor_id or invocation.user_id)
            if invocation
            else actor,
            session_id=invocation.session_id if invocation else session_id,
            run_id=invocation.run_id if invocation else None,
            scenario="transaction_batch_classification",
        ):
            return await classify(
                arguments, session_id=session_id, actor=actor, **kwargs
            )

    return ToolDef(
        name="bookkeeping_classify_batch",
        input_schema=BatchArguments.model_json_schema(),
        handler=handler,
        description_builder="Match import sources and classify categories and budget tags for normalized transaction "
        "rows in one registered JSON {items:[...]} artifact. Use once after account/type "
        "decisions and category setup. Requires more than 100 selected transactions "
        "after source matching, exclusions and limit. Does not parse CSV or change "
        "accounts, dates, amounts, "
        "types or source IDs. Uses batched Jev and one bounded fallback for unresolved fields. "
        "The runtime matches source occurrences against the ledger, excludes proven duplicates and "
        "selects up to limit rows in artifact order. Normalize the full requested source range, including "
        "paired transfer rows, before applying limit; do not truncate the source to limit first. "
        "Possible financial matches are review evidence, "
        "not proven duplicates. Return user-confirmed omissions as cumulative exclude_rows using "
        "original artifact row numbers. Balance corrections use import_source.record_kind=balance_adjustment; "
        "they need no consumption category or budget tag. No separate ledger paging or deduplication script. "
        "Returns classification_ref for editable suggestions and explicit unresolved "
        "fields with source context. For user answers, call this tool with the SAME "
        "items_artifact and returned classification_ref plus cumulative resolutions [{rows:[1,...],category_id?,tags?}]. "
        "Do not copy judgments, reconstruct paths or rewrite artifacts in analysis_exec. "
        "Pass the SAME items_artifact and classification_ref to propose_transactions; "
        "the runtime applies suggestions without another analysis script. Notes must preserve "
        "source product/service/purpose and user-confirmed context; short description alone "
        "can lose evidence. Raw judgments are reusable by reference. Unresolved optional categories/tags "
        "and possible duplicates can remain for draft review; they do not block proposal creation. "
        "Do not reclassify resolved rows.",
        catalog=ToolCatalogSpec(
            namespace="ledger",
            contract_version="2",
            permission_class="read",
            exposure="searchable",
        ),
        display=ToolDisplaySpec(
            user_facing_name="Classify transaction batch",
            group="ledger",
            capability_kind="analysis",
            result_kind="table",
        ),
        results=ToolResultSpec(
            output_schema=BatchResult.model_json_schema(),
            validate_output=lambda x: BatchResult.model_validate(x).model_dump(),
            fetch_tool_name="tool_result_fetch",
        ),
    )
