from __future__ import annotations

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


def test_installment_api_exposes_create_without_settle_or_delete() -> None:
    paths = app.openapi()["paths"]

    assert "/installments/preview" in paths
    assert "post" in paths["/installments"]
    assert "delete" not in paths["/installments/{installment_id}"]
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
    assert request.amount == 2963.8
    assert request.fee_basis.value == "per_period"
    assert request.fee_amount == 8.3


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
