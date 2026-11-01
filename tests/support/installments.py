"""Canonical installment fixtures, independent of tool registration."""

from decimal import Decimal


def plan(status):
    completed = status == "completed"
    return {
        "id": status,
        "name": f"Plan  18 {status}",
        "amount_basis": "principal_total",
        "amount": Decimal("100"),
        "fee_basis": "none",
        "currency": "HKD",
        "frequency": "monthly",
        "installments_total": 1,
        "installments_paid": int(completed),
        "repayment_total": Decimal("100"),
        "principal_total": Decimal("100"),
        "fee_total": Decimal("0"),
        "fee_per_period": Decimal("0"),
        "regular_payment_amount": Decimal("100"),
        "final_payment_amount": None if status == "needs_repair" else Decimal("100"),
        "paid_amount": Decimal("100") if completed else Decimal("0"),
        "remaining_amount": Decimal("0") if completed else Decimal("100"),
        "start_date": "2029-01-01",
        "next_due_date": "2029-01-01" if status in ("active", "needs_repair") else None,
        "account_id": "card",
        "category_id": f"category-{status}",
        "tags": ["Fixed Expenses", "设备"],
        "progress_basis": "historical_reported",
        "contract_version": 3,
        "status": status,
        "auto_post": False,
        "exclude_from_budget": False,
        "exclude_from_ei": False,
        "schedule": []
        if status == "needs_repair"
        else [
            {
                "sequence": 1,
                "due_date": "2029-01-01",
                "total": Decimal("100"),
                "principal": Decimal("100"),
                "fee": Decimal("0"),
                "currency": "HKD",
                "progress": "historical_reported" if completed else "scheduled",
            }
        ],
    }
