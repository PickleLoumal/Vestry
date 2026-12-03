"""Lossless projection into pending Vestry field names, never a posting API."""

from .validation import MISSING, normalize_date


def build_drafts(rows, plans, source_sha256, as_of):
    def known(value):
        return None if value in MISSING else value

    transactions = []
    for row in rows:
        fields = {
            "type": row["direction"]
            if row["direction"] in ("income", "expense", "transfer")
            else None,
            "amount": row["amount"],
            "currency": known(row["currency"]),
            "date": normalize_date(row["date"]),
            "description": row["description"],
            "source_account_id": None,
            "destination_account_id": None,
            "category_id": None,
            "tags": [tag] if (tag := known(row.get("budget_tag"))) else [],
            "notes": row.get("notes") or None,
            "idempotency_key": f"jev-csv:{source_sha256}:{row['source_row']}",
        }
        transactions.append(
            {
                "source_row": row["source_row"],
                "proposed_fields": fields,
                "identity_candidates": {
                    "source_account": row["account"],
                    "destination_account": row["counter_account"],
                    "category": row["category"],
                },
                "source_time": row["date"],
                "source_order_id": row["external_id"],
                "event": row["event"],
                "is_refund": row["is_refund"],
                "selection": row["selection"],
                "ready_to_submit": False,
                "required_resolution": [
                    "real_ledger_ids",
                    "account_native_currency_and_settlement",
                    "ledger_duplicate_check",
                    "review_and_confirmation",
                ]
                + (["refund_write_mapping"] if row["is_refund"] else []),
            }
        )
    recurring = []
    for plan in plans:
        fields = {
            "name": plan["description"],
            "amount": known(plan["proposed_amount"]),
            "currency": known(plan["currency"]),
            "account_id": None,
            "category_id": None,
            "auto_post": False,
        }
        if plan["plan_kind"] == "subscription":
            fields["as_of"] = as_of
            fields["schedule"] = {
                "frequency": known(plan["frequency"]),
                "subscription_date": known(plan["anchor_date"]),
                "timezone": known(plan["timezone"]),
            }
        elif plan["plan_kind"] == "installment":
            fields.update(
                {
                    k: known(plan[k])
                    for k in (
                        "frequency",
                        "amount_basis",
                        "fee_basis",
                        "fee_amount",
                        "installments_total",
                        "installments_paid",
                    )
                }
            )
            fields["start_date"] = known(plan["anchor_date"])
        recurring.append(
            {
                "candidate": plan["candidate"],
                "kind": plan["plan_kind"],
                "source_rows": plan["source_rows"],
                "proposed_fields": fields,
                "ready_to_submit": False,
            }
        )
    return {
        "transactions": transactions,
        "recurring": recurring,
        "contract": (
            "Pending fields only; null identities and incomplete contracts "
            "are not valid write requests. Export currency is not proof of "
            "account currency. No data is submitted."
        ),
    }
