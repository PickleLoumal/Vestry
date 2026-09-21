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
        "origin": "conversation",
        "idempotency_key": "proposal:installment:user-contract",
    }
    payload.update(overrides)
    return payload


@pytest.mark.asyncio
async def test_lifecycle_preserves_user_principal_total_through_preview_and_create() -> (  # noqa: E501
    None
):
    command = InstallmentCommand.from_mapping(_user_contract_payload())
    preview = build_installment_preview(command)
    repository = _CapturingInstallmentRepository()

    result = await InstallmentLifecycle(
        repository=repository,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    ).create(command)

    assert preview["summary"]["repayment_total"] == 3013.6
    assert preview["summary"]["principal_total"] == 2963.8
    assert preview["summary"]["fee_total"] == 49.8
    assert preview["summary"]["regular_payment_amount"] == 502.27
    assert preview["summary"]["final_payment_amount"] == 502.25
    assert sum(Decimal(str(row["total"])) for row in preview["schedule"]) == Decimal(
        "3013.60"
    )
    assert result == {"id": "installment-1"}
    assert repository.create_kwargs is not None
    assert repository.create_kwargs["contract"] == command.contract
    assert repository.create_kwargs["origin"] == "conversation"
    assert repository.create_kwargs["input_amount"] == Decimal("2963.80")


def test_statement_conversion_uses_same_create_contract_with_strict_principal() -> None:
    command = InstallmentCommand.from_mapping(
        _user_contract_payload(
            origin="statement_conversion",
            conversion_context={"statement_amount": "2963.80"},
        )
    )

    assert command.origin.value == "statement_conversion"
    assert command.conversion_context is not None
    assert command.conversion_context.statement_amount == Decimal("2963.80")

    with pytest.raises(
        ValueError,
        match="statement_amount must equal the normalized installment principal",
    ):
        InstallmentCommand.from_mapping(
            _user_contract_payload(
                origin="statement_conversion",
                conversion_context={"statement_amount": "2914.00"},
            )
        )
