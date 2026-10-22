from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.application.services import transaction_parse as module
from vestry.application.services.transaction_parse import TransactionParseService
from vestry.application.services.transaction_parse_contract import (
    TransactionParseContext,
    TransactionParseError,
    TransactionParseRequest,
)

PNG = "data:image/png;base64,iVBORw0KGgo="


def context() -> TransactionParseContext:
    return TransactionParseContext.model_validate(
        {
            "accounts": [
                {
                    "id": "local-hsbc",
                    "name": "HSBC Visa",
                    "currency": "HKD",
                    "card_last4": "4821",
                },
                {"id": "local-cash", "name": "Cash", "currency": "HKD"},
            ],
            "categories": [
                {
                    "id": "dining",
                    "name": "Dining",
                    "full_path": "Daily / Dining",
                    "type": "expense",
                },
                {
                    "id": "work-dining",
                    "name": "Dining",
                    "full_path": "Work / Dining",
                    "type": "expense",
                },
            ],
            "timezone": "Asia/Hong_Kong",
            "as_of": "2026-09-05",
            "default_currency": "HKD",
        }
    )


def transaction(**changes):
    return {
        "type": "expense",
        "amount": "80.10",
        "currency": "HKD",
        "description": "Lunch",
        "date": "2026-09-04",
        "status": "completed",
        "source_account_id": "local-hsbc",
        "category_id": "dining",
        **changes,
    }


def response(content):
    return {
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": content}],
            }
        ]
    }


def client(*rows):
    return SimpleNamespace(
        create=AsyncMock(return_value=response(json.dumps({"transactions": rows}))),
        close=AsyncMock(),
    )


@pytest.mark.asyncio
async def test_text_and_image_share_exact_amount_context_and_client(monkeypatch):
    llm = client(transaction())
    calls = []

    def resolve_client(slot, **options):
        calls.append((slot, options))
        return llm, SimpleNamespace(model="deepseek-v4-flash-vision-exp")

    monkeypatch.setattr(module, "resolve_provider_client", resolve_client)
    service = TransactionParseService()
    for images in ([], [PNG]):
        result = await service.parse("Lunch", images=images, context=context())
        assert result["amount_decimal"] == "80.10"
        assert result["amount"] == 80.1
        assert result["source_account_id"] == "local-hsbc"
        assert result["category_path"] == "Daily / Dining"
        assert result["confidence"] is None
        assert result["issues"] == []
    llm.close.assert_not_awaited()
    assert [options["input_modality"] for _, options in calls] == ["text", "image"]
    message = llm.create.call_args.kwargs["input"][1]["content"]
    assert message[1] == {"type": "input_image", "image_url": PNG}
    assert (
        json.loads(message[0]["text"])["context"]["accounts"][0]["id"] == "local-hsbc"
    )
    assert llm.create.call_args.kwargs["text"] == {"format": {"type": "json_object"}}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rows,code",
    [
        ([], "no_transaction"),
        ([transaction(), transaction(description="Taxi")], "multiple_transactions"),
        ([transaction(amount=None)], "amount_missing"),
        ([transaction(date=None)], "date_missing"),
        ([transaction(status="pending")], "payment_not_completed"),
        ([transaction(status="failed")], "payment_not_completed"),
        ([transaction(is_refund=True)], "refund_requires_review"),
        ([transaction(amount="80.123")], "invalid_amount_precision"),
    ],
)
async def test_unusable_screenshots_do_not_become_synthetic_transactions(rows, code):
    llm = client(*rows)
    with pytest.raises(TransactionParseError) as caught:
        await TransactionParseService(llm).parse(images=[PNG], context=context())
    assert caught.value.code == code
    llm.close.assert_not_awaited()


@pytest.mark.asyncio
async def test_ambiguous_identity_and_foreign_currency_are_preserved():
    llm = client(
        transaction(
            source_account_id=None,
            source_account_hint="cash",
            category_id=None,
            category_name="Dining",
            currency="USD",
        )
    )
    result = await TransactionParseService(llm).parse(images=[PNG], context=context())
    assert result["source_account_id"] == "local-cash"
    assert result["category_id"] is None
    assert result["currency"] == "USD"
    assert set(result["issues"]) == {"category_unresolved", "cross_currency"}
    llm.create.return_value = response(
        json.dumps(
            {
                "transactions": [
                    transaction(
                        source_account_id="foreign-account",
                        category_id="foreign-category",
                        currency=None,
                    )
                ]
            }
        )
    )
    result = await TransactionParseService(llm).parse(images=[PNG], context=context())
    assert result["source_account_id"] is None
    assert result["category_id"] is None
    assert result["currency"] is None
    assert "currency_missing" in result["issues"]


@pytest.mark.asyncio
async def test_transfer_uses_distinct_context_ids_and_has_no_category():
    llm = client(transaction(type="transfer", destination_account_id="local-cash"))
    result = await TransactionParseService(llm).parse("transfer", context=context())
    assert result["destination_account_id"] == "local-cash"
    assert result["category_id"] is None
    llm.create.return_value = response(
        json.dumps(
            {
                "transactions": [
                    transaction(type="transfer", destination_account_id="local-hsbc")
                ]
            }
        )
    )
    result = await TransactionParseService(llm).parse("transfer", context=context())
    assert result["destination_account_id"] is None
    assert "destination_account_unresolved" in result["issues"]


@pytest.mark.asyncio
async def test_text_date_default_uses_explicit_local_context():
    llm = client(transaction(date=None, currency=None))
    result = await TransactionParseService(llm).parse("lunch 80", context=context())
    assert result["date"] == "2026-09-05"
    assert result["currency"] == "HKD"
    assert result["issues"] == ["date_assumed"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content",
    ["{}", "```json\n{}\n```", '{"transactions":[{"type":"expense","amount":"NaN"}]}'],
)
async def test_invalid_model_output_is_a_failure(content):
    llm = client()
    llm.create.return_value = response(content)
    with pytest.raises(TransactionParseError) as caught:
        await TransactionParseService(llm).parse("lunch", context=context())
    assert caught.value.code == "invalid_model_output"
    assert caught.value.status_code == 502


@pytest.mark.asyncio
async def test_cancel_propagates_without_closing_process_shared_client(monkeypatch):
    llm = client()
    llm.create.side_effect = asyncio.CancelledError()
    monkeypatch.setattr(
        module,
        "resolve_provider_client",
        lambda *_args, **_kwargs: (llm, SimpleNamespace(model="deepseek-test")),
    )
    with pytest.raises(asyncio.CancelledError):
        await TransactionParseService().parse("lunch", context=context())
    llm.close.assert_not_awaited()


def test_input_contract_reuses_chat_image_validation_and_rejects_ambiguous_context():
    from pydantic import ValidationError

    from vestry.runtime.image_input import canonical_image_data_url

    assert TransactionParseRequest(images=[PNG]).images == [
        canonical_image_data_url(PNG)
    ]
    for payload in (
        {},
        {"text": "  "},
        {"images": ["https://example.test/image.png"]},
        {"images": [PNG.replace("image/png", "image/jpeg")]},
    ):
        with pytest.raises(ValidationError):
            TransactionParseRequest.model_validate(payload)
    duplicate = context().model_dump(mode="json")
    duplicate["accounts"].append(duplicate["accounts"][0])
    with pytest.raises(ValidationError, match="unique IDs"):
        TransactionParseContext.model_validate(duplicate)


@pytest.mark.asyncio
async def test_legacy_cli_parse_and_account_matcher_remain_supported(monkeypatch):
    loader = AsyncMock(return_value=context())
    monkeypatch.setattr(module, "load_transaction_parse_context", loader)
    llm = client(transaction())
    result = await TransactionParseService(llm).parse("Lunch 80.10")
    assert result["amount"] == 80.1
    loader.assert_awaited_once()
    accounts = [account.model_dump() for account in context().accounts]
    assert module._fuzzy_match_account("cash", accounts) == "local-cash"
    assert module._fuzzy_match_account("unknown", accounts) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("device_context", [False, True])
async def test_parse_accepts_caller_market_provider(monkeypatch, device_context):
    provider = SimpleNamespace()
    loader = AsyncMock(return_value=context())
    monkeypatch.setattr(module, "load_transaction_parse_context", loader)

    def unexpected_engine():
        pytest.fail("Parsing must reuse the caller's market provider")

    monkeypatch.setattr(module, "MarketDataEngine", unexpected_engine)
    service = TransactionParseService(
        client(transaction()), market_data_provider=provider
    )
    result = await service.parse(
        "Lunch 80.10", context=context() if device_context else None
    )

    assert result["amount_decimal"] == "80.10"
    assert result["source_account_id"] == "local-hsbc"
    if device_context:
        loader.assert_not_awaited()
    else:
        loader.assert_awaited_once_with(market_data_provider=provider)


@pytest.mark.asyncio
async def test_numeric_model_output_preserves_decimal_cents(monkeypatch):
    llm = client()
    raw = transaction(amount="99999999999999.99")
    content = json.dumps({"transactions": [raw]}).replace(
        '"99999999999999.99"', "99999999999999.99"
    )
    llm.create.return_value = response(content)
    result = await TransactionParseService(llm).parse("expense", context=context())
    assert result["amount_decimal"] == "99999999999999.99"
    monkeypatch.setattr(
        module, "load_transaction_parse_context", AsyncMock(return_value=context())
    )
    with pytest.raises(TransactionParseError, match="Review the amount"):
        await TransactionParseService(llm).parse("expense")
