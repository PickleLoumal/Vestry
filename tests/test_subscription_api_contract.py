from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from vestry.presentation.schemas.subscriptions import (
    SubscriptionAppStoreLookupResponse,
    SubscriptionCreateRequest,
    SubscriptionResponse,
    SubscriptionUpdateRequest,
)


def test_subscription_create_accepts_only_typed_schedule_contract() -> None:
    request = SubscriptionCreateRequest(
        name="Netflix",
        amount=18.0,
        currency="hkd",
        as_of="2026-08-02",
        schedule={
            "frequency": "monthly",
            "effective_from": "2026-05-03",
            "timezone": "Asia/Shanghai",
        },
        account_id=str(uuid4()),
    )

    payload = request.model_dump()

    assert request.currency == "HKD"
    assert request.source_url is None
    assert str(request.schedule.effective_from) == "2026-05-03"
    assert "day_of_month" not in request.schedule.model_dump()
    assert "billing_anchor_date" not in payload


def test_subscription_create_rejects_removed_day_mode() -> None:
    with pytest.raises(ValidationError, match="day_mode"):
        SubscriptionCreateRequest(
            name="Netflix",
            amount=18.0,
            currency="HKD",
            as_of="2026-08-02",
            schedule={
                "frequency": "monthly",
                "effective_from": "2026-08-20",
                "timezone": "Asia/Shanghai",
                "day_mode": "day_of_month",
            },
            account_id=str(uuid4()),
        )


def test_subscription_create_rejects_removed_day_of_month() -> None:
    with pytest.raises(ValidationError, match="day_of_month"):
        SubscriptionCreateRequest(
            name="Netflix",
            amount=18.0,
            currency="HKD",
            as_of="2026-08-02",
            schedule={
                "frequency": "monthly",
                "effective_from": "2026-08-20",
                "timezone": "Asia/Shanghai",
                "day_of_month": 20,
            },
            account_id=str(uuid4()),
        )


def test_subscription_create_normalizes_blank_source_url() -> None:
    request = SubscriptionCreateRequest(
        name="ChatGPT",
        source_url="   ",
        amount=18.0,
        currency="HKD",
        as_of="2026-08-02",
        schedule={
            "frequency": "monthly",
            "effective_from": "2026-08-20",
            "timezone": "Asia/Shanghai",
        },
        account_id=str(uuid4()),
    )

    assert request.source_url is None


def test_subscription_update_rejects_null_required_metadata() -> None:
    with pytest.raises(ValidationError, match="name"):
        SubscriptionUpdateRequest.model_validate(
            {
                "expected_version": 1,
                "as_of": "2026-08-02",
                "patch": {"name": None},
            }
        )


def test_subscription_response_exposes_revision_and_occurrence_identity() -> None:
    subscription_id = str(uuid4())
    revision_id = str(uuid4())
    occurrence_key = f"subscription:{subscription_id}:{revision_id}:2026-08-20"
    response = SubscriptionResponse.model_validate(
        {
            "id": subscription_id,
            "name": "Netflix",
            "source_url": "https://apps.apple.com/us/app/chatgpt/id6448311069",
            "icon_source": "app_store",
            "icon_key": "6448311069",
            "icon_url": "https://is1-ssl.mzstatic.com/image/thumb/app.png/512x512bb.jpg",
            "amount": 18.0,
            "currency": "HKD",
            "schedule": {
                "revision_id": revision_id,
                "frequency": "monthly",
                "effective_from": "2026-08-20",
                "effective_until": None,
                "timezone": "Asia/Shanghai",
            },
            "schedule_revisions": [
                {
                    "revision_id": revision_id,
                    "frequency": "monthly",
                    "effective_from": "2026-08-20",
                    "effective_until": None,
                    "timezone": "Asia/Shanghai",
                }
            ],
            "next_due_date": "2026-08-20",
            "next_due_occurrence_key": occurrence_key,
            "outstanding_occurrence_keys": [],
            "posted_occurrence_keys": [],
            "occurrence_bindings": [],
            "pause_intervals": [],
            "as_of": "2026-08-02",
            "version": 2,
            "created_at": "2026-05-01T00:00:00+00:00",
            "updated_at": "2026-08-02T00:00:00+00:00",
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
    assert (
        payload["icon_url"]
        == "https://is1-ssl.mzstatic.com/image/thumb/app.png/512x512bb.jpg"
    )
    assert "day_of_month" not in payload["schedule"]
    assert payload["next_due_date"] == "2026-08-20"
    assert payload["next_due_occurrence_key"] == occurrence_key
    assert payload["created_at"] == "2026-05-01T00:00:00+00:00"
    assert "billing_anchor_date" not in payload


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
