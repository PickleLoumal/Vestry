from __future__ import annotations

from uuid import uuid4

from vestry.presentation.schemas.subscriptions import (
    SubscriptionAppStoreLookupResponse,
    SubscriptionCreateRequest,
    SubscriptionResponse,
)


def test_subscription_create_accepts_billing_anchor_without_next_billing_date() -> None:
    request = SubscriptionCreateRequest(
        name="Netflix",
        amount=18.0,
        currency="hkd",
        billing_anchor_date="2026-05-03",
        account_id=str(uuid4()),
    )

    payload = request.model_dump()

    assert request.currency == "HKD"
    assert request.source_url is None
    assert str(request.billing_anchor_date) == "2026-05-03"
    assert "next_billing_date" not in payload


def test_subscription_create_normalizes_blank_source_url() -> None:
    request = SubscriptionCreateRequest(
        name="ChatGPT",
        source_url="   ",
        amount=18.0,
        currency="HKD",
        billing_anchor_date="2026-05-03",
        account_id=str(uuid4()),
    )

    assert request.source_url is None


def test_subscription_response_exposes_anchor_and_computed_next_due_date() -> None:
    response = SubscriptionResponse.model_validate(
        {
            "id": str(uuid4()),
            "name": "Netflix",
            "source_url": "https://apps.apple.com/us/app/chatgpt/id6448311069",
            "icon_source": "app_store",
            "icon_key": "6448311069",
            "icon_url": "https://is1-ssl.mzstatic.com/image/thumb/app.png/512x512bb.jpg",
            "amount": 18.0,
            "currency": "HKD",
            "frequency": "monthly",
            "billing_anchor_date": "2026-05-03",
            "next_due_date": "2026-06-03",
            "created_at": "2026-05-01T00:00:00+00:00",
            "paid_occurrence_dates": ["2026-05-03"],
            "category_id": None,
            "account_id": str(uuid4()),
            "tags": [],
            "auto_post": True,
            "active": True,
        }
    )

    payload = response.model_dump()

    assert payload["source_url"] == "https://apps.apple.com/us/app/chatgpt/id6448311069"
    assert payload["icon_source"] == "app_store"
    assert payload["icon_key"] == "6448311069"
    assert payload["icon_url"] == "https://is1-ssl.mzstatic.com/image/thumb/app.png/512x512bb.jpg"
    assert payload["billing_anchor_date"] == "2026-05-03"
    assert payload["next_due_date"] == "2026-06-03"
    assert payload["created_at"] == "2026-05-01T00:00:00+00:00"
    assert payload["paid_occurrence_dates"] == ["2026-05-03"]
    assert "next_billing_date" not in payload


def test_subscription_app_store_lookup_response_contract() -> None:
    response = SubscriptionAppStoreLookupResponse.model_validate(
        {
            "app_id": "6448311069",
            "name": "ChatGPT",
            "artwork_url": "https://is1-ssl.mzstatic.com/image/thumb/app.png/512x512bb.jpg",
            "bundle_id": "com.openai.chat",
            "source_url": "https://apps.apple.com/us/app/chatgpt/id6448311069",
        }
    )

    assert response.app_id == "6448311069"
    assert response.name == "ChatGPT"
    assert response.artwork_url is not None
