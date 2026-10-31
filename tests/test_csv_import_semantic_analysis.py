from __future__ import annotations

import json
from uuid import UUID

import pytest
from pydantic import ValidationError

from vestry.imports.contracts import CsvImportRow
from vestry.imports.semantic_analysis import (
    CsvSemanticClassification,
    analyze_csv_semantics,
    select_semantic_review_rows,
)

# Fullwidth names intentionally exercise Unicode account evidence matching.
_FULLWIDTH_WALLET = "Ｗａｌｌｅｔ"  # noqa: RUF001
_FULLWIDTH_VISA = "Ｖｉｓａ １２３４"  # noqa: RUF001


def _row(
    row_number: int,
    *,
    description: str,
    transaction_type: str = "expense",
    issues: tuple[dict, ...] = (),
    raw: dict[str, str] | None = None,
) -> CsvImportRow:
    return CsvImportRow(
        id=UUID(int=row_number),
        row_number=row_number,
        raw_data=raw or {"说明": description},
        normalized_data={
            "date": "2026-07-01",
            "description": description,
            "amount": 100.0,
            "currency": "CNY",
            "transaction_type": transaction_type,
            "account": {"id": None, "name": "零钱", "proposal_key": "wallet"},
        },
        confidence=1.0,
        decision="pending" if issues else "include",
        issues=issues,
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )


def test_layer_two_selects_only_uncertain_or_complex_semantic_rows() -> None:
    rows = (
        _row(1, description="Coffee"),
        _row(2, description="微信转账给 Alice"),
        _row(
            3,
            description="零钱提现",
            transaction_type="unknown",
            issues=(
                {
                    "code": "neutral_transaction",
                    "message": "Needs semantic analysis",
                    "field": "direction",
                },
            ),
        ),
        _row(
            4,
            description="Lunch",
            raw={"类型": "退款", "说明": "Lunch"},
        ),
    )

    selected = select_semantic_review_rows(
        rows,
        mapping={
            "relationships": [
                {"relationship_type": "refund", "source_row_index": 3}
            ]
        },
    )

    assert [row.row_number for row in selected] == [2, 3, 4]


class _RecordingJsonLLM:
    def __init__(self) -> None:
        self.payload: dict | None = None

    async def complete_json(self, **kwargs):
        self.payload = json.loads(kwargs["user_prompt"])
        return {
            "decisions": [
                {
                    "row_number": 2,
                    "classification": "expense",
                    "confidence": 0.98,
                    "reason": (
                        "A transfer to a person is spending, not an internal "
                        "account transfer."
                    ),
                    "related_row_numbers": [],
                    "source_account": "零钱",
                    "destination_account": None,
                    "requires_user_confirmation": False,
                }
            ]
        }


async def test_layer_two_keeps_missing_ai_decisions_for_manual_confirmation() -> None:
    llm = _RecordingJsonLLM()
    rows = (
        _row(2, description="微信转账给 Alice"),
        _row(3, description="信用卡还款"),
    )

    result = await analyze_csv_semantics(
        rows,
        llm,
        account_names=("零钱", "招商银行信用卡"),
    )

    assert llm.payload is not None
    assert [item["row_number"] for item in llm.payload["rows"]] == [2, 3]
    assert result.decisions[0].classification is CsvSemanticClassification.EXPENSE
    assert result.unresolved_row_numbers == (3,)


class _InventingAccountLLM:
    async def complete_json(self, **_kwargs):
        return {
            "decisions": [
                {
                    "row_number": 3,
                    "classification": "credit_card_payment",
                    "confidence": 0.99,
                    "reason": "Repayment",
                    "related_row_numbers": [],
                    "source_account": "Invented checking account",
                    "destination_account": "Visa 1234",
                    "requires_user_confirmation": False,
                }
            ]
        }


async def test_layer_two_cannot_auto_resolve_an_invented_account() -> None:
    result = await analyze_csv_semantics(
        (_row(3, description="信用卡还款"),),
        _InventingAccountLLM(),
        account_names=("零钱", "Visa 1234"),
    )

    assert result.decisions[0].requires_user_confirmation is True


@pytest.mark.parametrize("classification", ("transfer", "credit_card_payment"))
@pytest.mark.parametrize(
    ("source_account", "destination_account", "requires_confirmation"),
    (
        ("Wallet", "Visa 1234", False),
        (_FULLWIDTH_WALLET, "Visa 1234", False),
        ("Wallet", _FULLWIDTH_VISA, False),
        (_FULLWIDTH_WALLET, _FULLWIDTH_VISA, False),
        ("Unknown account", _FULLWIDTH_VISA, True),
        (_FULLWIDTH_WALLET, "Unknown account", True),
    ),
)
async def test_layer_two_compares_account_evidence_with_consistent_normalization(
    classification: str,
    source_account: str,
    destination_account: str,
    requires_confirmation: bool,
) -> None:
    class _AccountLLM:
        async def complete_json(self, **_kwargs):
            return {
                "decisions": [
                    {
                        "row_number": 3,
                        "classification": classification,
                        "confidence": 0.99,
                        "reason": "Transfer between the supplied accounts.",
                        "source_account": source_account,
                        "destination_account": destination_account,
                    }
                ]
            }

    result = await analyze_csv_semantics(
        (_row(3, description="信用卡还款"),),
        _AccountLLM(),
        account_names=("Wallet", _FULLWIDTH_WALLET, "Visa 1234", _FULLWIDTH_VISA),
    )

    decision = result.decisions[0]
    assert decision.requires_user_confirmation is requires_confirmation
    assert decision.source_account == source_account
    assert decision.destination_account == destination_account


@pytest.mark.parametrize(
    ("row_number", "related_row_numbers"),
    ((True, []), (3, [True])),
)
async def test_layer_two_rejects_boolean_row_numbers(
    row_number: object,
    related_row_numbers: list[object],
) -> None:
    class _BooleanRowNumberLLM:
        async def complete_json(self, **_kwargs):
            return {
                "decisions": [
                    {
                        "row_number": row_number,
                        "classification": "expense",
                        "confidence": 0.99,
                        "reason": "Invalid boolean row identifier.",
                        "related_row_numbers": related_row_numbers,
                    }
                ]
            }

    with pytest.raises(ValidationError):
        await analyze_csv_semantics(
            (_row(3, description="Transfer to Alice"),),
            _BooleanRowNumberLLM(),
        )
