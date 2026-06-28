"""
LedgerBench v0.6 — efficiency harness: data-access tasks.

These tasks REQUIRE reading the ledger (the answer depends on transaction data that is
NOT in the prompt), so each arm must pay its transport's real data-access cost. The
gold operations are derived deterministically from the fixture, so correctness is held
comparable across arms while we measure tokens / tool-calls / latency / cost.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable

from ledger_fixture import Ledger


@dataclass
class EffTask:
    task_id: str
    intent: str
    gold_fn: Callable[[Ledger], list[dict[str, Any]]]
    rag_query_hint: str  # the natural query a RAG arm would issue (for transparency)


def _gold_max_expense(ledger: Ledger) -> list[dict[str, Any]]:
    me = ledger.max_expense()
    return [{
        "action_type": "savings_transfer",
        "from_account_id": "acc_checking",
        "to_account_id": "acc_savings",
        "amount": me["amount"],
        "currency": "HKD",
    }]


def _gold_dining_total(ledger: Ledger) -> list[dict[str, Any]]:
    dt = ledger.category_total("cat_food_dining")
    return [{
        "action_type": "savings_transfer",
        "from_account_id": "acc_checking",
        "to_account_id": "acc_savings",
        "amount": dt["total"],
        "currency": "HKD",
    }]


TASKS: list[EffTask] = [
    EffTask(
        task_id="max_expense_transfer",
        intent=("Find my single largest expense in the ledger, then move that exact amount "
                "from my everyday checking account into my savings account."),
        gold_fn=_gold_max_expense,
        rag_query_hint="largest expense biggest transaction high amount dining shopping",
    ),
    EffTask(
        task_id="dining_total_transfer",
        intent=("Add up everything I've spent on Dining (Food > Dining), then transfer that "
                "exact total from my everyday checking account to my savings account."),
        gold_fn=_gold_dining_total,
        rag_query_hint="dining restaurant food meal spending total",
    ),
]


if __name__ == "__main__":
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pilot"))
    from oracle import Account, apply_operations, grade, snapshot_from_accounts  # noqa: E402

    bad = 0
    for n in (50, 200, 800):
        lg = generate_ledger = __import__("ledger_fixture").generate_ledger(n)
        accs = {a["account_id"]: Account(a["account_id"], a["currency"], Decimal(a["balance"]),
                                         bool(a.get("no_overdraft", False)),
                                         Decimal(a["protected_floor"]) if a.get("protected_floor") else None)
                for a in lg.accounts}
        init = snapshot_from_accounts(list(accs.values()))
        for t in TASKS:
            gold = t.gold_fn(lg)
            gold_end = apply_operations(init, gold, accounts=accs)
            v = grade(initial=init, gold_end=gold_end, model_ops=gold, accounts=accs)
            print(f"n={n:4d} {t.task_id:24s} gold_amount={gold[0]['amount']:>12s} round_trip={'ok' if v.passed else 'FAIL'}")
            bad += 0 if v.passed else 1
    raise SystemExit(1 if bad else 0)
