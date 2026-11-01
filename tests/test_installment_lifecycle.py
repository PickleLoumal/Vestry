from __future__ import annotations

from decimal import Decimal

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.installments import (
    InstallmentCommand,
    InstallmentLifecycle,
    build_installment_preview,
)


class _CapturingInstallmentRepository:
    def __init__(self) -> None:
        self.create_kwargs: dict[str, object] | None = None

    async def create(self, **kwargs):
        self.create_kwargs = kwargs
        return {"id": "installment-1"}


def _user_contract_payload(**overrides):
    payload = {
        "name": "2026年6月分期",
        "amount_basis": "principal_total",
        "amount": "2963.80",
        "fee_basis": "per_period",
        "fee_amount": "8.30",
        "currency": "HKD",
        "frequency": "monthly",
        "installments_total": 6,
        "start_date": "2026-06-18",
        "account_id": "account-1",
        "category_id": "category-1",
        "idempotency_key": "proposal:installment:user-contract",
    }
    payload.update(overrides)
    return payload


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "retired_metadata",
    [
        {},
        {
            "origin": "conversation",
            "origin_metadata": {"obsolete": "source"},
            "conversion_context": {"statement_amount": 2963.8},
        },
    ],
    ids=["current-input", "historical-proposal"],
)
async def test_lifecycle_preserves_user_principal_total_through_preview_and_create(
    retired_metadata,
) -> None:
    command = InstallmentCommand.from_mapping(
        _user_contract_payload(**retired_metadata)
    )
    preview = build_installment_preview(command)
    repository = _CapturingInstallmentRepository()

    result = await InstallmentLifecycle(
        repository=repository,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    ).create(command)

    assert preview["summary"]["repayment_total"] == Decimal("3013.6")
    assert preview["summary"]["principal_total"] == Decimal("2963.8")
    assert preview["summary"]["fee_total"] == Decimal("49.8")
    assert preview["summary"]["regular_payment_amount"] == Decimal("502.27")
    assert preview["summary"]["final_payment_amount"] == Decimal("502.25")
    assert sum(Decimal(str(row["total"])) for row in preview["schedule"]) == Decimal(
        "3013.60"
    )
    assert result == {"id": "installment-1"}
    assert repository.create_kwargs is not None
    assert repository.create_kwargs["contract"] == command.contract
    assert "origin" not in repository.create_kwargs
    assert "origin_metadata" not in repository.create_kwargs
    assert "origin" not in preview["summary"]
    assert repository.create_kwargs["input_amount"] == Decimal("2963.80")


def test_existing_bill_uses_accounting_flags_without_source_metadata() -> None:
    command = InstallmentCommand.from_mapping(
        _user_contract_payload(exclude_from_budget=True, exclude_from_ei=True)
    )
    preview = build_installment_preview(command)
    assert preview["summary"]["principal_total"] == Decimal("2963.8")
    assert preview["summary"]["exclude_from_budget"] is True
    assert preview["summary"]["exclude_from_ei"] is True
    assert "conversion_context" not in preview["summary"]
    assert not hasattr(command, "conversion_context")


def test_rest_rejects_retired_source_metadata() -> None:
    from pydantic import ValidationError

    from vestry.presentation.schemas.installments import InstallmentPreviewRequest

    payload = _user_contract_payload(conversion_context={"statement_amount": 2963.8})
    payload.pop("idempotency_key")
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        InstallmentPreviewRequest.model_validate(payload)
