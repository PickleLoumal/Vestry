from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from vestry.presentation.app import app
from vestry.presentation.schemas.installments import InstallmentCreateRequest


def _canonical_request() -> dict[str, object]:
    return {
        "name": "2026年6月分期",
        "amount_basis": "repayment_total",
        "amount": 2963.8,
        "fee_basis": "per_period",
        "fee_amount": 8.3,
        "currency": "HKD",
        "frequency": "monthly",
        "installments_total": 6,
        "start_date": "2026-06-18",
        "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "category_id": "bbbbbbbb-cccc-dddd-eeee-ffffffffffff",
        "idempotency_key": "api:installment:2026-06",
    }


def test_installment_api_exposes_reviewed_deletion_without_settle() -> None:
    paths = app.openapi()["paths"]

    assert "/installments/preview" in paths
    assert "post" in paths["/installments"]
    assert "delete" in paths["/installments/{installment_id}"]
    assert "get" in paths["/installments/{installment_id}/delete-preview"]
    assert "/installments/settle" not in paths
    assert "/installments/settle/preview" not in paths


def test_installment_create_schema_rejects_derived_accounting_inputs() -> None:
    payload = {
        **_canonical_request(),
        "total_amount": 3013.6,
        "installment_amount": 502.27,
    }

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        InstallmentCreateRequest.model_validate(payload)


def test_installment_create_schema_accepts_the_user_repayment_total_contract() -> None:
    request = InstallmentCreateRequest.model_validate(_canonical_request())

    assert request.amount_basis.value == "repayment_total"
    assert request.amount == Decimal("2963.8")
    assert request.fee_basis.value == "per_period"
    assert request.fee_amount == Decimal("8.3")


@pytest.mark.asyncio
@pytest.mark.parametrize("preview", [True, False])
async def test_amendment_routes_project_json_terms(monkeypatch, preview):
    from unittest.mock import AsyncMock

    from fastapi import HTTPException

    from vestry.presentation.routers import installments
    from vestry.presentation.schemas.installments import InstallmentUpdateRequest

    terms = _canonical_request()
    terms.pop("idempotency_key")
    request = InstallmentUpdateRequest(
        terms=terms, expected_revision=0, expected_installments_paid=0
    )
    lifecycle = AsyncMock()
    lifecycle.update.side_effect = ValueError("probe completed")
    monkeypatch.setattr(installments, "_lifecycle", lambda: lifecycle)
    route = (
        installments.preview_installment_update
        if preview
        else installments.update_installment
    )
    with pytest.raises(HTTPException, match="probe completed"):
        await route(request, "installment-id")
    projected = lifecycle.update.call_args.kwargs["terms"]
    assert type(projected["amount_basis"]) is str
    assert projected["amount_basis"] == "repayment_total"
    assert type(projected["fee_basis"]) is str
    assert projected["start_date"] == "2026-06-18"


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome, status", [(None, 404), (ValueError("changed"), 409)])
async def test_delete_route_maps_missing_and_stale_confirmation(
    monkeypatch, outcome, status
):
    from unittest.mock import AsyncMock

    from fastapi import HTTPException

    from vestry.presentation.routers import installments
    from vestry.presentation.schemas.installments import InstallmentDeleteRequest

    lifecycle = AsyncMock()
    if isinstance(outcome, Exception):
        lifecycle.delete.side_effect = outcome
    else:
        lifecycle.delete.return_value = outcome
    monkeypatch.setattr(installments, "_lifecycle", lambda: lifecycle)
    request = InstallmentDeleteRequest(expected_snapshot="a" * 64)
    with pytest.raises(HTTPException) as error:
        await installments.delete_installment(request, "plan-id")
    assert error.value.status_code == status
    lifecycle.delete.assert_awaited_once_with(
        "plan-id", expected_snapshot="a" * 64, delete_generated_transactions=False
    )


@pytest.mark.asyncio
async def test_delete_route_forwards_explicit_transaction_removal(monkeypatch):
    from unittest.mock import AsyncMock

    from vestry.presentation.routers import installments
    from vestry.presentation.schemas.installments import InstallmentDeleteRequest

    lifecycle = AsyncMock()
    lifecycle.delete.return_value = {"success": True, "deleted_transaction_count": 3}
    monkeypatch.setattr(installments, "_lifecycle", lambda: lifecycle)
    request = InstallmentDeleteRequest(
        expected_snapshot="a" * 64, delete_generated_transactions=True
    )
    result = await installments.delete_installment(request, "plan-id")
    assert result.deleted_transaction_count == 3
    lifecycle.delete.assert_awaited_once_with(
        "plan-id", expected_snapshot="a" * 64, delete_generated_transactions=True
    )


def test_delete_requires_a_reviewed_snapshot():
    from vestry.presentation.schemas.installments import InstallmentDeleteRequest

    with pytest.raises(ValidationError):
        InstallmentDeleteRequest(delete_generated_transactions=True)
