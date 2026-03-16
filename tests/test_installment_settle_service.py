from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from vestry.application.services.installments import build_preview


def test_preview_without_first_payment_when_settle_before_first_due():
    preview = build_preview(
        settle_date=date(2026, 3, 1),
        first_due_date=date(2026, 3, 15),
        first_payment_date=None,
        frequency="monthly",
        installments_total=3,
        installment_amount=Decimal("100"),
    )

    assert preview.record_first_payment is False
    assert preview.installments_paid_after_settle == 0
    assert preview.next_due_date == date(2026, 3, 15)


def test_preview_requires_first_payment_date_when_first_payment_is_recorded():
    with pytest.raises(ValueError):
        build_preview(
            settle_date=date(2026, 3, 20),
            first_due_date=date(2026, 3, 15),
            first_payment_date=None,
            frequency="monthly",
            installments_total=3,
            installment_amount=Decimal("100"),
        )


def test_preview_advances_next_due_date_using_frequency():
    preview = build_preview(
        settle_date=date(2026, 3, 20),
        first_due_date=date(2026, 3, 15),
        first_payment_date=date(2026, 3, 20),
        frequency="weekly",
        installments_total=3,
        installment_amount=Decimal("100"),
    )

    assert preview.record_first_payment is True
    assert preview.installments_paid_after_settle == 1
    assert preview.next_due_date == date(2026, 3, 22)
