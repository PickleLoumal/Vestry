"""Shared REST/Chat history diagnosis and existing proposal approval adapter."""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.analysis_runtime.contracts import analysis_session_scope_id
from vestry.application.services.ledger_diagnostics import json_records
from vestry.application.services.ledger_history_repair import LedgerHistoryRepairService
from vestry.application.services.proposal_models import grouped_tool_result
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


class LedgerHistoryProposalRequest(BaseModel):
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
            session_id=analysis_session_scope_id(owner_id=owner, session_id=session_id),
            call_id=str(uuid4()),
            tool_name="ledger_diagnostics_read",
            output={"owner": owner, "preview": preview},
            summary="Verified history repair preview",
            reference_kind="json_ref",
            fetch_tool_name=None,
        )
        ref = stored.reference_id
    return LedgerHistoryReadResult.model_validate(
        {**snapshot, "preview": json_records(preview), "preview_ref": ref}
    ).model_dump(mode="json")


async def propose_ledger_history(
    request: LedgerHistoryProposalRequest,
    *,
    owner: str,
    session_id: str,
    proposal_service,
    store=None,
) -> dict:
    store = store or FileToolResultStore()
    stored = await asyncio.to_thread(
        store.fetch,
        session_id=analysis_session_scope_id(owner_id=owner, session_id=session_id),
        reference_id=request.preview_ref,
        view="full",
    )
    value = stored.get("value") or {}
    if (
        value.get("owner") != owner
        or stored.get("tool_name") != "ledger_diagnostics_read"
    ):
        raise ValueError("History preview does not belong to this owner and session")
    preview = value["preview"]
    if not preview["verification"].get("rollback_verified"):
        raise ValueError("History preview was not successfully rehearsed")
    # The full immutable before/after plan lives in the existing proposal
    # revision; the execution receipt commits in the same approval transaction.
    document = await proposal_service.create_single_item_group(
        session_id=session_id,
        actor=owner,
        action_type="repair_ledger_history",
        kind="ledger_history_repair",
        title="修复历史余额",
        summary="确认当前余额和所选期间流水完整，审核补偿清单后重建历史；今天各账户原币余额保持不变。",  # noqa: RUF001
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
    return grouped_tool_result(
        document=document,
        summary="历史余额修复已准备，等待审批。",  # noqa: RUF001
    )
