from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from vestry.presentation.dependencies import auth as auth_dep
from vestry.presentation.routers import installments
from vestry.presentation.schemas import installments as installment_schemas


def _installments_app() -> FastAPI:
    app = FastAPI()
    app.include_router(installments.router, prefix="/installments")
    return app


def _payload() -> dict[str, object]:
    return {
        "name": "Kyoto/2026",
        "account_id": "account-1",
        "category_id": "category-1",
        "currency": "HKD",
        "total_amount": 3013.59,
        "original_amount": 2963.80,
        "installments_total": 6,
        "installment_amount": 502.27,
        "fee_total": 49.79,
        "fee_per_period": 8.30,
        "frequency": "monthly",
        "settle_date": "2026-03-16",
        "first_due_date": "2026-03-15",
        "first_payment_date": "2026-03-16",
        "auto_post": False,
        "notes": "Converted from card installment",
        "conversion_context": {"statement_amount": 2963.80},
    }


def _use_dev_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VESTRY_API_TOKEN", "dev-token")
    monkeypatch.setattr(auth_dep, "_supabase_auth_enabled", lambda: False)


def test_settle_request_schemas_include_frequency_and_dates():
    preview_request = getattr(
        installment_schemas, "InstallmentSettlePreviewRequest", None
    )
    settle_request = getattr(installment_schemas, "InstallmentSettleRequest", None)

    assert preview_request is not None
    assert settle_request is not None

    preview_fields = preview_request.model_fields
    settle_fields = settle_request.model_fields

    for field_name in (
        "frequency",
        "settle_date",
        "first_due_date",
        "first_payment_date",
        "conversion_context",
    ):
        assert field_name in preview_fields
        assert field_name in settle_fields


def test_settle_response_schemas_include_timeline_and_confirmation():
    preview_response = getattr(
        installment_schemas, "InstallmentSettlePreviewResponse", None
    )
    settle_response = getattr(installment_schemas, "InstallmentSettleResponse", None)
    confirmation_response = getattr(
        installment_schemas, "InstallmentConfirmationSnapshotResponse", None
    )

    assert preview_response is not None
    assert settle_response is not None
    assert confirmation_response is not None
    assert "timeline" in preview_response.model_fields
    assert "confirmation" in settle_response.model_fields
    assert "adjustment_transaction_id" in settle_response.model_fields
    assert "snapshot" in confirmation_response.model_fields


def test_installment_response_schema_includes_frequency():
    assert "frequency" in installment_schemas.InstallmentResponse.model_fields


def test_create_schema_derives_next_due_date_from_first_due_anchor() -> None:
    payload = {
        "name": "Imported plan",
        "account_id": "account-1",
        "currency": "HKD",
        "total_amount": 1200,
        "original_amount": 1200,
        "installments_total": 12,
        "installments_paid": 2,
        "installment_amount": 100,
        "frequency": "monthly",
        "start_date": "2026-01-31",
    }

    request = installment_schemas.InstallmentCreateRequest.model_validate(payload)
    assert request.next_due_date.isoformat() == "2026-03-31"

    payload["next_due_date"] = "2026-03-28"
    with pytest.raises(ValidationError, match="immutable installment schedule"):
        installment_schemas.InstallmentCreateRequest.model_validate(payload)


def test_update_schema_only_allows_non_financial_contract_metadata() -> None:
    allowed = installment_schemas.InstallmentUpdateRequest.model_validate(
        {"name": "Renamed", "notes": "Issuer ref", "auto_post": False}
    )
    assert allowed.name == "Renamed"

    with pytest.raises(ValidationError):
        installment_schemas.InstallmentUpdateRequest.model_validate(
            {"installment_amount": 1, "status": "cancelled"}
        )

    with pytest.raises(ValidationError):
        installment_schemas.InstallmentPayRequest.model_validate(
            {"next_due_date": "2026-08-01"}
        )


def test_settle_request_rejects_non_preset_tenor_and_inconsistent_fee_inputs():
    payload = _payload()
    payload["installments_total"] = 5

    with pytest.raises(ValidationError):
        installment_schemas.InstallmentSettleRequest.model_validate(payload)

    inconsistent_payload = _payload()
    inconsistent_payload["fee_total"] = 120
    inconsistent_payload["fee_per_period"] = 21

    with pytest.raises(ValidationError):
        installment_schemas.InstallmentSettleRequest.model_validate(
            inconsistent_payload
        )


def test_settle_request_rejects_amounts_that_do_not_form_one_cash_contract() -> None:
    payload = _payload()
    payload.update(
        {
            "total_amount": 3000,
            "original_amount": 3000,
            "installment_amount": 1033,
            "fee_total": 99,
            "fee_per_period": 16.5,
        }
    )

    with pytest.raises(
        ValidationError,
        match="total_amount must equal original_amount plus fee_total",
    ):
        installment_schemas.InstallmentSettleRequest.model_validate(payload)


def test_settle_request_requires_a_quantified_source_or_statement() -> None:
    payload = _payload()
    payload.update(
        {
            "total_amount": 3099,
            "original_amount": 3000,
            "installments_total": 3,
            "installment_amount": 1033,
            "fee_total": 99,
            "fee_per_period": 33,
            "conversion_context": {"statement_note": "March statement"},
        }
    )

    with pytest.raises(ValidationError, match="statement_amount is required"):
        installment_schemas.InstallmentSettleRequest.model_validate(payload)

    payload.pop("conversion_context")
    with pytest.raises(
        ValidationError,
        match="source_transaction_id or conversion_context is required",
    ):
        installment_schemas.InstallmentSettleRequest.model_validate(payload)


def test_installment_schemas_accept_one_cent_fee_rounding_difference():
    settle_payload = _payload()

    settle_request = installment_schemas.InstallmentSettleRequest.model_validate(
        settle_payload
    )

    assert settle_request.fee_total == 49.79
    assert settle_request.fee_per_period == 8.3

    create_request = installment_schemas.InstallmentCreateRequest.model_validate(
        {
            "name": "购物分期",
            "account_id": "account-1",
            "category_id": "category-1",
            "currency": "HKD",
            "total_amount": 3013.59,
            "original_amount": 2963.8,
            "installments_total": 6,
            "installment_amount": 502.27,
            "frequency": "monthly",
            "start_date": "2026-06-18",
            "next_due_date": "2026-06-18",
            "fee_total": 49.79,
            "fee_per_period": 8.3,
        }
    )

    assert create_request.fee_total == 49.79
    assert create_request.fee_per_period == 8.3


def test_settle_preview_returns_confirmation_payload(monkeypatch):
    class _Service:
        async def preview(self, request):
            return {
                "summary": {
                    "name": request.name,
                    "account_id": request.account_id,
                    "category_id": request.category_id,
                    "currency": request.currency,
                    "total_amount": float(request.total_amount),
                    "installments_total": request.installments_total,
                    "installment_amount": float(request.installment_amount),
                    "frequency": request.frequency,
                    "settle_date": request.settle_date.isoformat(),
                    "first_due_date": request.first_due_date.isoformat(),
                    "first_payment_date": request.first_payment_date.isoformat(),
                    "record_first_payment": True,
                    "next_due_date": "2026-04-15",
                    "auto_post": request.auto_post,
                    "notes": request.notes,
                },
                "timeline": [
                    {
                        "sequence": 1,
                        "due_date": "2026-03-15",
                        "amount": 502.27,
                        "currency": "HKD",
                        "recorded_at_settle": True,
                    }
                ],
                "record_first_payment": True,
                "installments_paid_after_settle": 1,
                "next_due_date": "2026-04-15",
            }

    _use_dev_auth(monkeypatch)
    monkeypatch.setattr(installments, "_service", lambda: _Service(), raising=False)
    client = TestClient(_installments_app())

    response = client.post(
        "/installments/settle/preview",
        json=_payload(),
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["summary"]["name"] == "Kyoto/2026"
    assert body["timeline"][0]["sequence"] == 1
    assert body["record_first_payment"] is True


def test_settle_returns_installment_and_confirmation_snapshot(monkeypatch):
    class _Service:
        async def settle(self, request):
            return {
                "installment": {
                    "id": "inst-1",
                    "name": request.name,
                    "currency": request.currency,
                    "total_amount": request.total_amount,
                    "installments_total": request.installments_total,
                    "installments_paid": 1,
                    "installment_amount": request.installment_amount,
                    "fee_total": 0.0,
                    "fee_per_period": 0.0,
                    "start_date": request.first_due_date.isoformat(),
                    "next_due_date": "2026-04-15",
                    "account_id": request.account_id,
                    "category_id": request.category_id,
                    "source_transaction_id": None,
                    "status": "active",
                    "auto_post": request.auto_post,
                    "notes": request.notes,
                    "transaction_id": "txn-1",
                    "payment_date": request.first_payment_date.isoformat(),
                },
                "record_first_payment": True,
                "first_payment_transaction_id": "txn-1",
                "confirmation": {
                    "id": "conf-1",
                    "installment_id": "inst-1",
                    "snapshot": {
                        "summary": {"name": request.name},
                        "timeline": [{"sequence": 1, "due_date": "2026-03-15"}],
                    },
                },
            }

    _use_dev_auth(monkeypatch)
    monkeypatch.setattr(installments, "_service", lambda: _Service(), raising=False)
    client = TestClient(_installments_app())

    response = client.post(
        "/installments/settle",
        json=_payload(),
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["installment"]["id"] == "inst-1"
    assert body["first_payment_transaction_id"] == "txn-1"
    assert body["confirmation"]["snapshot"]["timeline"][0]["sequence"] == 1


def test_create_installment_passes_frequency_to_repository(monkeypatch):
    captured: dict[str, object] = {}

    class _Repo:
        async def create(self, **kwargs):
            captured.update(kwargs)
            return {
                "id": "inst-create-1",
                "name": kwargs["name"],
                "total_amount": float(kwargs["total_amount"]),
                "original_amount": None,
                "currency": kwargs["currency"],
                "frequency": kwargs["frequency"],
                "installments_total": kwargs["installments_total"],
                "installments_paid": kwargs["installments_paid"],
                "installment_amount": float(kwargs["installment_amount"]),
                "fee_total": 0.0,
                "fee_per_period": 0.0,
                "start_date": kwargs["start_date"].isoformat(),
                "next_due_date": kwargs["next_due_date"].isoformat(),
                "account_id": kwargs["account_id"],
                "category_id": kwargs["category_id"],
                "source_transaction_id": None,
                "status": "active",
                "auto_post": False,
                "exclude_from_budget": False,
                "exclude_from_ei": False,
                "notes": None,
            }

    _use_dev_auth(monkeypatch)
    monkeypatch.setattr(installments, "_repo", lambda: _Repo(), raising=False)
    client = TestClient(_installments_app())

    response = client.post(
        "/installments",
        json={
            "name": "Manual installment",
            "account_id": "account-1",
            "category_id": "category-1",
            "currency": "HKD",
            "total_amount": 1200,
            "installments_total": 12,
            "installments_paid": 2,
            "installment_amount": 100,
            "frequency": "yearly",
            "start_date": "2026-04-15",
            "next_due_date": "2028-04-15",
            "auto_post": False,
            "onboarding_idempotency_key": "import-installment-001",
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert captured["frequency"] == "yearly"
    assert captured["installments_paid"] == 2
    assert captured["onboarding_idempotency_key"] == "import-installment-001"
