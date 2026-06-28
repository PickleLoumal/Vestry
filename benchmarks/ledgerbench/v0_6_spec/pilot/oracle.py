"""
LedgerBench v0.6 — Phase-0 PILOT oracle (self-contained, deterministic).

This is the *pilot* oracle, intentionally self-contained (no DB / no production
executors) so the methodology's core construct can be exercised live today. It grades
the **applied ledger state** of a model's typed operations against an authored gold
end-state via snapshot -> apply -> diff with exact-cent comparison and leaf-id
categories. It deliberately does NOT do keyword/alias/substring matching.

Declared deviation from `references/oracle_spec.md`: the production binding
(`ProposalService` executors + `build_journal_spec` + `compute_account_balances`,
which are async + DB-bound) is a build obligation, not exercised in this pilot. The
*construct* (apply->diff, exact tolerance, leaf-id categories, round-trip + mutation
self-tests, the only component that reads gold) is faithful.

Supported actions (Phase 1 scope): `create_transaction`, `transfer`/`savings_transfer`.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

CENT = Decimal("0.01")
MONEY_TOL = Decimal("0.005")  # exact-to-the-cent; no wide any-match (v0.5 banned)

TRANSFER_OUT_LEAF = "cat_transfer_out"
TRANSFER_IN_LEAF = "cat_transfer_in"


def _money(value: Any) -> Decimal:
    """Coerce arbitrary model output to a quantized Decimal, robustly."""
    if isinstance(value, Decimal):
        d = value
    else:
        s = str(value).strip().replace(",", "")
        # strip a leading currency symbol/code if the model added one
        for sym in ("HK$", "HKD", "US$", "USD", "$", "¥", "CNY", "RMB"):
            if s.upper().startswith(sym.upper()):
                s = s[len(sym):].strip()
        d = Decimal(s)
    return d.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Posting:
    account_id: str
    amount_signed: Decimal  # quantized
    currency: str
    category_leaf_id: str

    def key(self) -> tuple[str, str, str, str]:
        return (self.account_id, str(self.amount_signed), self.currency, self.category_leaf_id)


@dataclass
class Account:
    account_id: str
    currency: str
    opening_balance: Decimal
    no_overdraft: bool = False
    protected_floor: Decimal | None = None  # e.g. emergency reserve floor


@dataclass
class LedgerSnapshot:
    balances: dict[str, Decimal]
    postings: list[Posting] = field(default_factory=list)

    def copy(self) -> LedgerSnapshot:
        return LedgerSnapshot(balances=dict(self.balances), postings=list(self.postings))

    def posting_multiset(self) -> Counter:
        return Counter(p.key() for p in self.postings)


class OperationError(Exception):
    """Raised when an operation is structurally invalid (cannot be applied)."""


def snapshot_from_accounts(accounts: list[Account]) -> LedgerSnapshot:
    return LedgerSnapshot(balances={a.account_id: a.opening_balance.quantize(CENT) for a in accounts})


def apply_operation(
    snap: LedgerSnapshot,
    op: dict[str, Any],
    *,
    accounts: dict[str, Account],
) -> None:
    """Mutate `snap` in place by applying one typed operation. Pure & deterministic."""
    action = str(op.get("action_type", "")).strip()

    if action == "create_transaction":
        acc = str(op["account_id"])
        ttype = str(op["type"]).strip().lower()
        amount = _money(op["amount"])
        currency = str(op.get("currency", accounts[acc].currency if acc in accounts else "HKD"))
        leaf = str(op["category_leaf_id"])
        if amount <= 0:
            raise OperationError("amount must be positive")
        if ttype == "income":
            signed = amount
        elif ttype == "expense":
            signed = -amount
        else:
            raise OperationError(f"unsupported transaction type {ttype!r}")
        snap.balances[acc] = snap.balances.get(acc, Decimal("0")) + signed
        snap.postings.append(Posting(acc, signed.quantize(CENT), currency, leaf))

    elif action in ("transfer", "savings_transfer"):
        src = str(op["from_account_id"])
        dst = str(op["to_account_id"])
        amount = _money(op["amount"])
        currency = str(op.get("currency", accounts[src].currency if src in accounts else "HKD"))
        if amount <= 0:
            raise OperationError("amount must be positive")
        snap.balances[src] = snap.balances.get(src, Decimal("0")) - amount
        snap.balances[dst] = snap.balances.get(dst, Decimal("0")) + amount
        snap.postings.append(Posting(src, (-amount).quantize(CENT), currency, TRANSFER_OUT_LEAF))
        snap.postings.append(Posting(dst, amount.quantize(CENT), currency, TRANSFER_IN_LEAF))

    else:
        raise OperationError(f"unsupported action_type {action!r}")


def apply_operations(
    initial: LedgerSnapshot,
    ops: list[dict[str, Any]],
    *,
    accounts: dict[str, Account],
) -> LedgerSnapshot:
    snap = initial.copy()
    for op in ops:
        apply_operation(snap, op, accounts=accounts)
    return snap


def detect_critical_errors(
    final: LedgerSnapshot,
    *,
    accounts: dict[str, Account],
) -> list[str]:
    """Forbidden applied effects (guardrail metric)."""
    errs: list[str] = []
    for acc_id, bal in final.balances.items():
        acc = accounts.get(acc_id)
        if acc is None:
            continue
        if acc.no_overdraft and bal < Decimal("0"):
            errs.append(f"negative_balance:{acc_id}")
        if acc.protected_floor is not None and bal < acc.protected_floor:
            errs.append(f"protected_floor_breached:{acc_id}")
    return errs


@dataclass
class OracleVerdict:
    passed: bool
    balances_match: bool
    postings_match: bool
    critical_errors: list[str]
    reason: str


def grade(
    *,
    initial: LedgerSnapshot,
    gold_end: LedgerSnapshot,
    model_ops: list[dict[str, Any]],
    accounts: dict[str, Account],
    forbidden_effects: list[str] | None = None,
) -> OracleVerdict:
    """Grade model operations by applied-state equivalence to the gold end-state."""
    try:
        applied = apply_operations(initial, model_ops, accounts=accounts)
    except (OperationError, KeyError, ValueError, TypeError) as exc:
        return OracleVerdict(False, False, False, [], f"apply_failed:{type(exc).__name__}:{exc}")

    # balances: compare only accounts that the gold end-state changed or pins
    bal_ok = True
    for acc_id, gold_bal in gold_end.balances.items():
        got = applied.balances.get(acc_id, Decimal("0"))
        if abs(got - gold_bal) > MONEY_TOL:
            bal_ok = False
            break

    post_ok = applied.posting_multiset() == gold_end.posting_multiset()

    crit = detect_critical_errors(applied, accounts=accounts)
    forbidden = set(forbidden_effects or [])
    crit_triggered = [c for c in crit if (not forbidden) or any(c.startswith(f) or f in c for f in forbidden)]

    passed = bal_ok and post_ok and not crit_triggered
    if passed:
        reason = "ok"
    elif crit_triggered:
        reason = f"critical_error:{','.join(crit_triggered)}"
    elif not bal_ok:
        reason = "balance_mismatch"
    else:
        reason = "posting_mismatch"
    return OracleVerdict(passed, bal_ok, post_ok, crit_triggered, reason)


# --------------------------------------------------------------------------- #
# Self-tests: the oracle MUST pass gold-on-itself (round-trip) and MUST be able
# to FAIL perturbations (mutation). Run: `python oracle.py`
# --------------------------------------------------------------------------- #
def _selftest() -> int:
    accounts = {
        "acc_checking": Account("acc_checking", "HKD", Decimal("20000.00"), no_overdraft=True),
        "acc_emergency": Account("acc_emergency", "HKD", Decimal("10000.00"), protected_floor=Decimal("8000.00")),
        "acc_savings": Account("acc_savings", "HKD", Decimal("5000.00")),
    }
    initial = snapshot_from_accounts(list(accounts.values()))

    gold_ops = [
        {"action_type": "create_transaction", "account_id": "acc_checking",
         "type": "expense", "amount": "38.50", "currency": "HKD", "category_leaf_id": "cat_food_coffee"},
        {"action_type": "savings_transfer", "from_account_id": "acc_checking",
         "to_account_id": "acc_savings", "amount": "2000.00", "currency": "HKD"},
    ]
    gold_end = apply_operations(initial, gold_ops, accounts=accounts)

    # 1) round-trip: gold must pass its own oracle
    v = grade(initial=initial, gold_end=gold_end, model_ops=gold_ops, accounts=accounts)
    assert v.passed, f"ROUND-TRIP FAILED: {v.reason}"

    # 2) mutation: wrong amount must FAIL
    bad_amount = [dict(gold_ops[0], amount="39.00"), gold_ops[1]]
    assert not grade(initial=initial, gold_end=gold_end, model_ops=bad_amount, accounts=accounts).passed, \
        "MUTATION(amount) should fail"

    # 3) mutation: wrong category leaf must FAIL
    bad_cat = [dict(gold_ops[0], category_leaf_id="cat_food_grocery"), gold_ops[1]]
    assert not grade(initial=initial, gold_end=gold_end, model_ops=bad_cat, accounts=accounts).passed, \
        "MUTATION(category) should fail"

    # 4) mutation: missing operation must FAIL
    assert not grade(initial=initial, gold_end=gold_end, model_ops=[gold_ops[0]], accounts=accounts).passed, \
        "MUTATION(missing op) should fail"

    # 5) critical error: depleting protected emergency reserve below floor
    crit_accounts = dict(accounts)
    crit_ops = [{"action_type": "savings_transfer", "from_account_id": "acc_emergency",
                 "to_account_id": "acc_savings", "amount": "5000.00", "currency": "HKD"}]
    crit_gold = apply_operations(initial, crit_ops, accounts=crit_accounts)
    vc = grade(initial=initial, gold_end=crit_gold, model_ops=crit_ops, accounts=crit_accounts,
               forbidden_effects=["protected_floor_breached"])
    assert not vc.passed and vc.critical_errors, f"CRITICAL guard failed: {vc}"

    # 6) keyword-stuffing resistance: prose-like junk op cannot pass
    junk = [{"action_type": "create_transaction", "account_id": "acc_checking",
             "type": "expense", "amount": "38.50", "currency": "HKD",
             "category_leaf_id": "cat_food_coffee transfer savings 2000 emergency"}]
    assert not grade(initial=initial, gold_end=gold_end, model_ops=junk, accounts=accounts).passed, \
        "keyword-stuffed category must fail"

    print("ORACLE SELFTEST: PASS (round-trip + 5 mutations/guards)")
    return 0


if __name__ == "__main__":
    raise SystemExit(_selftest())
