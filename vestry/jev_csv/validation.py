"""Mechanical checks only: never repair or replace Jev's semantic answers."""

import re
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation

from vestry.application.services.transaction_semantics import (
    requires_budget_tag,
    requires_category,
)
from vestry.ledger.tag_query import CANONICAL_LEDGER_TAGS

from .prompts import EVENTS

MISSING = (None, "", "none", "unknown")
CLASSIFICATION_CHECKS = (
    "missing_category",
    "category_type_mismatch",
    "missing_budget_tag",
)


def normalize_amount(value):
    """Copy an unambiguous decimal without rounding or guessing locale."""
    if value is None:
        return None
    text = str(value).strip()
    text = re.sub(r"^[¥￥$]\s*", "", text)
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", text):
        return None
    try:
        number = Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None
    return format(number, "f") if number.is_finite() else None


def normalize_date(value):
    """Project the source calendar date without guessing or changing timezones."""
    try:
        return datetime.fromisoformat(value).date().isoformat()
    except (TypeError, ValueError):
        return None


def valid_date(value):
    return normalize_date(value) is not None


def same_account(left, right):
    # Equality checks do not change either provider-selected endpoint.
    def identity(value):
        aliases = {"余额", "账户余额", "账户余额(个人余额)"}
        return "余额" if value in aliases else str(value).removeprefix("中国")

    return left not in MISSING and identity(left) == identity(right)


def validate_rows(rows, categories):
    findings = []
    for row in rows:
        issues = []
        direction = row["direction"]
        classification = dict.fromkeys(
            CLASSIFICATION_CHECKS,
            "unknown" if direction == "unknown" else "not_applicable",
        )
        findings.append(
            {
                "source_row": row["source_row"],
                "issues": issues,
                "classification_checks": classification,
            }
        )
        event = EVENTS.get(row["event"])
        if event is None or any(row[k] != event[k] for k in ("direction", "is_refund")):
            issues.append("event_contract_mismatch")
        if direction == "unknown" or row["selection"] == "needs_review":
            issues.append("semantic_analysis_unresolved")
        if (row.get("source_direction"), direction) in (
            ("支出", "income"),
            ("收入", "expense"),
        ):
            issues.append("explicit_source_direction_conflict")
        if direction == "no_posting":
            if row["selection"] == "retain":
                issues.append("nonmovement_selected_for_posting")
        elif direction in ("income", "expense", "transfer"):
            amount = normalize_amount(row.get("amount"))
            excluded_zero = (
                row["selection"] == "exclude_nonmovement"
                and amount is not None
                and Decimal(amount) == 0
            )
            if excluded_zero:
                continue
            if row["selection"] == "exclude_nonmovement":
                issues.append("monetary_event_excluded")
            if not valid_date(row.get("date")):
                issues.append("invalid_date")
            if amount is None or Decimal(amount) <= 0:
                issues.append("invalid_amount")
            if row.get("currency") not in ("CNY", "HKD", "USD"):
                issues.append("invalid_currency")
            if row.get("account") in MISSING:
                issues.append("unresolved_account")
            if direction == "transfer":
                if row.get("counter_account") in MISSING:
                    issues.append("unresolved_destination_account")
                elif same_account(row.get("account"), row["counter_account"]):
                    issues.append("same_transfer_account")
            elif row.get("counter_account") != "none":
                issues.append("unexpected_destination_account")
            category = row.get("category")
            if requires_category(direction):
                classification["missing_category"] = (
                    "issue" if category in MISSING else "pass"
                )
                if category not in MISSING:
                    if category not in categories:
                        issues.append("category_not_in_catalog")
                        classification["category_type_mismatch"] = "unknown"
                    else:
                        classification["category_type_mismatch"] = (
                            "pass"
                            if categories[category]["type"] == direction
                            else "issue"
                        )
            elif category not in MISSING:
                issues.append("transfer_category_supplied")
            if requires_budget_tag(direction):
                classification["missing_budget_tag"] = (
                    "pass"
                    if row.get("budget_tag") in CANONICAL_LEDGER_TAGS
                    else "issue"
                )
            issues.extend(
                code for code, status in classification.items() if status == "issue"
            )
            if row.get("is_refund"):
                issues.append("refund_write_mapping_required")
    return {
        "rows": findings,
        "issue_counts": dict(Counter(code for r in findings for code in r["issues"])),
        "integration_blockers": [
            "real_ledger_identity_resolution_not_run",
            "ledger_duplicate_check_not_run",
            "ledger_write_not_run",
        ],
        "posting_ready": False,
    }


def validate_plans(plans):
    findings = []
    for plan in plans:
        missing = []
        kind = plan["plan_kind"]
        if kind == "not_a_plan":
            findings.append(
                {
                    "candidate": plan["candidate"],
                    "status": "not_applicable",
                    "missing": [],
                }
            )
            continue
        if kind not in ("subscription", "installment"):
            missing.append("recurring_type")
        frequencies = (
            ("weekly", "monthly", "yearly")
            if kind == "installment"
            else ("weekly", "monthly", "quarterly", "yearly")
        )
        if plan["frequency"] not in frequencies:
            missing.append("recurring_frequency")
        amount = normalize_amount(plan["proposed_amount"])
        if amount is None or Decimal(amount) <= 0:
            missing.append("recurring_amount")
        if not valid_date(plan["anchor_date"]):
            missing.append("recurring_schedule")
        if plan["currency"] in MISSING:
            missing.append("currency")
        if kind == "subscription" and plan["timezone"] in MISSING:
            missing.append("timezone")
        if kind == "installment":
            if plan["amount_basis"] not in (
                "principal_total",
                "principal_per_period",
                "repayment_total",
                "repayment_per_period",
            ):
                missing.append("recurring_amount_basis")
            if plan["fee_basis"] not in ("none", "total", "per_period"):
                missing.append("recurring_fee_basis")
            if (
                plan["fee_basis"] in ("total", "per_period")
                and normalize_amount(plan.get("fee_amount")) is None
            ):
                missing.append("recurring_fee_amount")
            for field in ("installments_total", "installments_paid"):
                if not str(plan[field]).isdigit():
                    missing.append("recurring_" + field)
            if all(
                str(plan[k]).isdigit()
                for k in ("installments_total", "installments_paid")
            ) and (
                not 0
                <= int(plan["installments_paid"])
                < int(plan["installments_total"])
            ):
                missing.append("installment_progress_invalid")
        missing.extend(
            ["real_account_id", "current_contract_confirmation", "user_confirmation"]
        )
        if plan["creation_readiness"] == "ready":
            missing.append("model_readiness_overclaim")
        findings.append(
            {
                "candidate": plan["candidate"],
                "status": "needs_confirmation",
                "missing": missing,
            }
        )
    return {"plans": findings, "creation_ready": 0}
