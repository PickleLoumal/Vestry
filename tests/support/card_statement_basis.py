"""Inputs for pure statement tests without opening snapshots or journal revisions.

Repository integration tests use the real canonical PostgreSQL balance service.
"""

from datetime import timedelta
from decimal import Decimal

from vestry.ledger.services.credit_card_statements import (
    build_statement_drafts as build,
)
from vestry.ledger.services.credit_card_statements import (
    statement_cycles,
)


def build_statement_drafts(**kwargs):
    if "ledger_balances_by_date" not in kwargs:
        day = kwargs["first_cycle_start"]
        end = kwargs["as_of"]
        amounts = {}
        for flow in kwargs["flows"]:
            if flow.get("date") is not None:
                amounts[flow["date"]] = amounts.get(flow["date"], Decimal(0)) + Decimal(
                    str(flow["card_amount_signed"])
                )
        balance = -kwargs["opening_owed"]
        balances = {}
        while day <= end:
            balance += amounts.get(day, Decimal(0))
            balances[day] = balance
            day += timedelta(days=1)
        kwargs["ledger_balances_by_date"] = balances
    cycles = statement_cycles(
        statement_day=kwargs.pop("statement_day"),
        payment_due_day=kwargs.pop("payment_due_day"),
        first_cycle_start=kwargs.pop("first_cycle_start"),
        as_of=kwargs["as_of"],
        preserved_cycles=kwargs.pop("preserved_cycles", None),
    )
    return build(cycles=cycles, **kwargs)
