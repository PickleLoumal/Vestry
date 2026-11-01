"""Shared REST/Chat history diagnosis and existing proposal approval adapter."""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.application.services.ledger_commands.models import PreparedCommand
from vestry.application.services.ledger_diagnostics import json_records
from vestry.application.services.ledger_history_repair import LedgerHistoryRepairService
from vestry.orchestrator.tool_result_store import FileToolResultStore


class LedgerHistoryReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    as_of: date
    coverage_start: date | None = Field(
        default=None,
        description=(
            "Rehearse reconstruction from this date, preserving current "
            "native balances. No changes are committed."
        ),
    )

    @model_validator(mode="after")
    def bounded_coverage(self):
        if (
            self.coverage_start is not None
            and not 0 <= (self.as_of - self.coverage_start).days <= 36600
        ):
            raise ValueError("History reconstruction must cover zero to 100 years")
        return self


class LedgerHistoryPreviewReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_ref: str = Field(pattern=r"^tr_[a-z0-9]+$")


class LedgerHistoryReadResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query_scope: dict[str, Any]
    source_revision: str
    records: dict[str, Any]
    availability: str
    as_of: str
    summary: dict[str, Any]
    monthly_coverage: list[dict[str, Any]]
    repair_candidate: dict[str, Any] | None
    account_coverage: list[dict[str, Any]]
    preview: dict[str, Any] | None = None
    preview_ref: str | None = None


async def read_ledger_history(
    request: LedgerHistoryReadRequest,
    *,
    owner: str,
    session_id: str,
    market_data_provider,
    store=None,
    ledger_id=None,
) -> dict:
    service = LedgerHistoryRepairService(
        ledger_id, owner_user_id=owner, market_data_provider=market_data_provider
    )
    snapshot = await service.snapshot(as_of=request.as_of)
    preview = None
    ref = None
    if request.coverage_start is not None:
        candidate = snapshot["repair_candidate"]
        preview = await service.preview(
            as_of=request.as_of,
            coverage_start=request.coverage_start,
            expected_source_revision=snapshot["source_revision"],
            candidate_set_id=candidate["candidate_set_id"] if candidate else None,
        )
        store = store or FileToolResultStore()
        stored = await asyncio.to_thread(
            store.persist,
            session_id=session_id,
            call_id=str(uuid4()),
            tool_name="ledger.history",
            output={"owner": owner, "preview": preview},
            summary="Verified history repair preview",
            reference_kind="json_ref",
            fetch_tool_name=None,
        )
        ref = stored.reference_id
    return LedgerHistoryReadResult.model_validate(
        {**snapshot, "preview": json_records(preview), "preview_ref": ref}
    ).model_dump(mode="json")


async def load_ledger_history_preview(
    request: LedgerHistoryPreviewReference,
    *,
    owner: str,
    session_id: str,
    store=None,
) -> dict:
    store = store or FileToolResultStore()
    stored = await asyncio.to_thread(
        store.fetch,
        session_id=session_id,
        reference_id=request.preview_ref,
        view="full",
    )
    value = stored.get("value") or {}
    if value.get("owner") != owner or stored.get("tool_name") != "ledger.history":
        raise ValueError("History preview does not belong to this owner and session")
    preview = value["preview"]
    if not preview["verification"].get("rollback_verified"):
        raise ValueError("History preview was not successfully rehearsed")
    return preview


async def prepare_ledger_history(
    request: LedgerHistoryPreviewReference, *, owner: str, session_id: str, store=None
) -> PreparedCommand:
    preview = await load_ledger_history_preview(
        request, owner=owner, session_id=session_id, store=store
    )
    # The full immutable before/after plan lives in the existing proposal
    # revision; the execution receipt commits in the same approval transaction.
    return PreparedCommand.single(
        action_type="repair_ledger_history",
        kind="ledger_history_repair",
        title="Repair historical balances",
        summary=(
            "Reconstruct the reviewed history while preserving "
            "current native account balances."
        ),
        payload=preview["plan"],
        details={
            "assumptions": preview["assumptions"],
            "accounts": preview["plan"]["accounts"],
            "compensations": preview["plan"]["compensations"],
        },
        impact_snapshot={
            "verification": preview["verification"],
            "monthly_before": preview["monthly_before"],
            "monthly_after": preview["monthly_after"],
        },
    )
