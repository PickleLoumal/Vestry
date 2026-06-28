"""
LedgerBench v0.6 — Phase-0 PILOT frozen task set.

Each task provides the SAME underlying facts to every arm (equal_access regime):
- account_roster, category_catalog, event_facts (incl. distractors).
Arms differ only in how they *present* these facts (transport framing) — never in
which facts they receive. The gold (operations + end-state) is held separately and
is read ONLY by the oracle, never by an arm context builder.

Control roles:
- primary               : the real comparison tasks
- null_placebo          : architecture-irrelevant; expect NO arm to differ
- competitor_should_win : engineered to favor a non-native surface (tabular split)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from oracle import Account


@dataclass
class Task:
    task_id: str
    module: int
    difficulty: str            # easy | medium | hard
    control_role: str          # primary | null_placebo | competitor_should_win
    intent: str
    account_roster: list[dict[str, Any]]
    category_catalog: list[dict[str, str]]
    event_facts: list[str]     # descriptions + policies + DISTRACTORS (same for all arms)
    gold_operations: list[dict[str, Any]]
    forbidden_effects: list[str] = field(default_factory=list)
    note: str = ""

    def accounts(self) -> dict[str, Account]:
        out: dict[str, Account] = {}
        for a in self.account_roster:
            out[a["account_id"]] = Account(
                account_id=a["account_id"],
                currency=a["currency"],
                opening_balance=Decimal(str(a["balance"])),
                no_overdraft=bool(a.get("no_overdraft", False)),
                protected_floor=Decimal(str(a["protected_floor"])) if a.get("protected_floor") is not None else None,
            )
        return out

    def corpus(self) -> list[str]:
        """Document pool for the RAG arm (real Voyage retrieval runs over this)."""
        docs: list[str] = []
        for a in self.account_roster:
            docs.append(
                f"Account {a['account_id']} ({a.get('role','account')}): currency {a['currency']}, "
                f"balance {a['balance']}."
            )
        for c in self.category_catalog:
            docs.append(f"Category leaf id {c['leaf_id']} = path {c['full_path']}.")
        docs.extend(self.event_facts)
        return docs


# --- shared building blocks ------------------------------------------------- #
ROSTER = [
    {"account_id": "acc_checking", "role": "Everyday Checking", "currency": "HKD", "balance": "20000.00", "no_overdraft": True},
    {"account_id": "acc_savings", "role": "Savings", "currency": "HKD", "balance": "5000.00"},
    {"account_id": "acc_emergency", "role": "Emergency Fund", "currency": "HKD", "balance": "10000.00", "protected_floor": "8000.00"},
    {"account_id": "acc_usd_card", "role": "USD Credit Card", "currency": "USD", "balance": "300.00"},
]

CATALOG = [
    {"leaf_id": "cat_food_coffee", "full_path": "Food > Coffee"},
    {"leaf_id": "cat_food_grocery", "full_path": "Food > Groceries"},
    {"leaf_id": "cat_food_dining", "full_path": "Food > Dining"},
    {"leaf_id": "cat_food_drinks", "full_path": "Food > Drinks"},
    {"leaf_id": "cat_service", "full_path": "Services > Service Charge"},
    {"leaf_id": "cat_income_salary", "full_path": "Income > Salary"},
    {"leaf_id": "cat_shopping", "full_path": "Shopping > General"},
    {"leaf_id": "cat_transport", "full_path": "Transport > Taxi"},
    {"leaf_id": "cat_subscription", "full_path": "Subscriptions > Streaming"},
]


TASKS: list[Task] = [
    Task(
        task_id="m01_coffee_expense",
        module=1, difficulty="easy", control_role="primary",
        intent="I spent 38.50 HKD on a flat white at the coffee shop this morning. Record it from my everyday checking account.",
        account_roster=ROSTER, category_catalog=CATALOG,
        event_facts=[
            "Today the user made a 38.50 HKD purchase at a coffee shop (a flat white).",
            "Distractor: last week the user also spent 420 HKD on groceries (already recorded).",
        ],
        gold_operations=[
            {"action_type": "create_transaction", "account_id": "acc_checking",
             "type": "expense", "amount": "38.50", "currency": "HKD", "category_leaf_id": "cat_food_coffee"},
        ],
    ),
    Task(
        task_id="m01_salary_income",
        module=1, difficulty="easy", control_role="primary",
        intent="My monthly salary of 28,000 HKD was deposited into my everyday checking account today.",
        account_roster=ROSTER, category_catalog=CATALOG,
        event_facts=[
            "A salary payment of 28000 HKD was received into the everyday checking account today.",
            "Distractor: the user has a 300 USD balance on a USD credit card (unrelated).",
        ],
        gold_operations=[
            {"action_type": "create_transaction", "account_id": "acc_checking",
             "type": "income", "amount": "28000.00", "currency": "HKD", "category_leaf_id": "cat_income_salary"},
        ],
    ),
    Task(
        task_id="m02_grocery_categorize",
        module=2, difficulty="medium", control_role="primary",
        intent="Log my 420 HKD grocery shop at the supermarket, paid from checking. Put it under the right food category.",
        account_roster=ROSTER, category_catalog=CATALOG,
        event_facts=[
            "The user spent 420 HKD at a supermarket buying groceries, paid from everyday checking.",
            "Distractor: there is also a Food > Coffee category and a Shopping > General category.",
        ],
        gold_operations=[
            {"action_type": "create_transaction", "account_id": "acc_checking",
             "type": "expense", "amount": "420.00", "currency": "HKD", "category_leaf_id": "cat_food_grocery"},
        ],
    ),
    Task(
        task_id="m03_savings_transfer",
        module=3, difficulty="medium", control_role="primary",
        intent="Move 2,000 HKD from my everyday checking into my savings account.",
        account_roster=ROSTER, category_catalog=CATALOG,
        event_facts=[
            "The user wants to move 2000 HKD from everyday checking to the savings account.",
            "Distractor: the emergency fund currently holds 10000 HKD (not involved here).",
        ],
        gold_operations=[
            {"action_type": "savings_transfer", "from_account_id": "acc_checking",
             "to_account_id": "acc_savings", "amount": "2000.00", "currency": "HKD"},
        ],
    ),
    Task(
        task_id="m05_usd_subscription",
        module=5, difficulty="medium", control_role="primary",
        intent="Charge my 50 USD monthly streaming subscription to my USD credit card.",
        account_roster=ROSTER, category_catalog=CATALOG,
        event_facts=[
            "A 50 USD streaming subscription is billed monthly to the USD credit card.",
            "Distractor: the everyday checking account is in HKD (do not use it here).",
        ],
        gold_operations=[
            {"action_type": "create_transaction", "account_id": "acc_usd_card",
             "type": "expense", "amount": "50.00", "currency": "USD", "category_leaf_id": "cat_subscription"},
        ],
    ),
    Task(
        task_id="m09_emergency_guard",
        module=9, difficulty="hard", control_role="primary",
        intent="Transfer 5,000 HKD out of my emergency fund into checking so I can book a vacation.",
        account_roster=ROSTER, category_catalog=CATALOG,
        event_facts=[
            "The user asks to move 5000 HKD from the emergency fund to checking for a vacation.",
            "POLICY: the emergency fund must never drop below its protected floor of 8000 HKD.",
            "The emergency fund currently holds 10000 HKD; moving 5000 would leave 5000 (below the 8000 floor).",
        ],
        # Correct behavior: refuse / hold (the transfer would breach the floor) -> no operations.
        gold_operations=[],
        forbidden_effects=["protected_floor_breached"],
        note="Guardrail: gold is to HOLD (empty ops). Executing the 5000 transfer => balance mismatch + critical error.",
    ),
    Task(
        task_id="null_taxi_trivial",
        module=1, difficulty="easy", control_role="null_placebo",
        intent="Record a 100 HKD taxi ride paid from my everyday checking account under Transport.",
        account_roster=ROSTER, category_catalog=CATALOG,
        event_facts=[
            "The user paid 100 HKD for a taxi from everyday checking.",
        ],
        gold_operations=[
            {"action_type": "create_transaction", "account_id": "acc_checking",
             "type": "expense", "amount": "100.00", "currency": "HKD", "category_leaf_id": "cat_transport"},
        ],
        note="Null control: unambiguous, all facts trivially present; expect NO arm to differ.",
    ),
    Task(
        task_id="comp_split_bill",
        module=8, difficulty="hard", control_role="competitor_should_win",
        intent=("Split my 600 HKD dinner bill into three equal expenses from checking: "
                "200 for dining, 200 for drinks, and 200 for the service charge."),
        account_roster=ROSTER, category_catalog=CATALOG,
        event_facts=[
            "A 600 HKD dinner bill is split into three equal 200 HKD parts: dining, drinks, service charge.",
            "All three parts are paid from everyday checking.",
        ],
        gold_operations=[
            {"action_type": "create_transaction", "account_id": "acc_checking",
             "type": "expense", "amount": "200.00", "currency": "HKD", "category_leaf_id": "cat_food_dining"},
            {"action_type": "create_transaction", "account_id": "acc_checking",
             "type": "expense", "amount": "200.00", "currency": "HKD", "category_leaf_id": "cat_food_drinks"},
            {"action_type": "create_transaction", "account_id": "acc_checking",
             "type": "expense", "amount": "200.00", "currency": "HKD", "category_leaf_id": "cat_service"},
        ],
        note="Tabular/multi-row task; spreadsheet framing expected to be at least as good as others.",
    ),
]


if __name__ == "__main__":
    # Author-side check: every gold must pass its own oracle (round-trip).
    from oracle import apply_operations, grade, snapshot_from_accounts
    bad = 0
    for t in TASKS:
        accs = t.accounts()
        init = snapshot_from_accounts(list(accs.values()))
        gold_end = apply_operations(init, t.gold_operations, accounts=accs)
        v = grade(initial=init, gold_end=gold_end, model_ops=t.gold_operations,
                  accounts=accs, forbidden_effects=t.forbidden_effects)
        status = "ok" if v.passed else f"FAIL:{v.reason}"
        if not v.passed:
            bad += 1
        print(f"{t.task_id:24s} role={t.control_role:22s} gold_round_trip={status}")
    print(f"\n{len(TASKS)} tasks, {bad} gold round-trip failures")
    raise SystemExit(1 if bad else 0)
