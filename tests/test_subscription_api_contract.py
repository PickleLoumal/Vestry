from __future__ import annotations

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER

from datetime import date
from uuid import uuid4

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from vestry.application.services.subscription_schedule_contract import (
    SubscriptionScheduleInput,
)
from vestry.application.services.subscription_tool_contract import (
    SubscriptionProposalArguments,
)
from vestry.ledger.business_date import business_date_scope
from vestry.presentation.schemas.subscriptions import (
    SubscriptionAppStoreLookupResponse,
    SubscriptionCreateRequest,
    SubscriptionResponse,
    SubscriptionUpdateRequest,
)


@pytest.mark.parametrize(
    "field,value",
    [
        ("effective_from", "2026-09-09"),
        ("weekday", 2),
        ("month_of_year", 9),
        ("quarter_phase_month", 3),
        ("day_of_month", 1),
        ("day_mode", "end_of_month"),
    ],
)
def test_schedule_rejects_every_independent_date_input(field, value):
    with pytest.raises(ValidationError, match=field):
        SubscriptionScheduleInput.model_validate(
            {
                "frequency": "monthly",
                "subscription_date": "2026-09-09",
                "timezone": "Asia/Hong_Kong",
                field: value,
            }
        )


def test_missing_date_defaults_to_business_today_and_explicit_date_wins():
    with business_date_scope(date(2026, 9, 9)):
        assert SubscriptionScheduleInput(
            frequency="monthly", timezone="Asia/Hong_Kong"
        ).subscription_date == date(2026, 9, 9)
        for chosen in (date(2026, 9, 8), date(2026, 9, 10)):
            assert (
                SubscriptionScheduleInput(
                    frequency="monthly",
                    timezone="Asia/Hong_Kong",
                    subscription_date=chosen,
                ).subscription_date
                == chosen
            )


def test_subscription_compound_update_has_the_same_tool_and_rest_fields() -> None:
    change = {
        "action": "update",
        "subscription_id": str(uuid4()),
        "active": True,
        "schedule_change": {
            "frequency": "monthly",
            "subscription_date": "2026-09-09",
            "timezone": "Asia/Hong_Kong",
        },
    }
    args = {"as_of": "2026-09-09", "changes": [change]}
    Draft202012Validator(SubscriptionProposalArguments.model_json_schema()).validate(
        args
    )
    validated = SubscriptionProposalArguments.model_validate(args)
    request = SubscriptionUpdateRequest.model_validate(
        {
            "expected_version": 7,
            "as_of": args["as_of"],
            **validated.changes[0].model_dump(exclude={"action", "subscription_id"}),
        }
    )
    assert request.active is True
    assert str(request.schedule_change.subscription_date) == "2026-09-09"


@pytest.mark.parametrize(
    "change",
    [
        {"action": "resume", "subscription_id": str(uuid4())},
        {"action": "delete", "subscription_id": str(uuid4()), "active": True},
        {
            "action": "update",
            "subscription_id": str(uuid4()),
            "patch": {"active": True},
        },
        {"action": "update", "subscription_id": str(uuid4()), "active": "true"},
    ],
)
def test_subscription_tool_rejects_wrong_action_fields(change) -> None:
    with pytest.raises(ValidationError):
        SubscriptionProposalArguments.model_validate(
            {"as_of": "2026-09-09", "changes": [change]}
        )


@pytest.mark.asyncio
async def test_subscription_clear_category_survives_normalization_and_replay() -> None:
    from vestry.agents.ledger.tools import _normalize_update_subscription_payload

    payload = {
        "subscription_id": str(uuid4()),
        "expected_version": 1,
        "as_of": "2026-09-09",
        "patch": {"category_id": None},
    }
    normalized = await _normalize_update_subscription_payload(payload, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER)
    assert normalized["patch"] == {"category_id": None}
    assert await _normalize_update_subscription_payload(normalized, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER) == normalized


def test_subscription_create_accepts_only_typed_schedule_contract() -> None:
    request = SubscriptionCreateRequest(
        name="Netflix",
        amount=18.0,
        currency="hkd",
        as_of="2026-08-02",
        schedule={
            "frequency": "monthly",
            "subscription_date": "2026-05-03",
            "timezone": "Asia/Shanghai",
        },
        account_id=str(uuid4()),
    )

    payload = request.model_dump()

    assert request.currency == "HKD"
    assert request.source_url is None
    assert str(request.schedule.subscription_date) == "2026-05-03"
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
                "subscription_date": "2026-08-20",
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
                "subscription_date": "2026-08-20",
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
            "subscription_date": "2026-08-20",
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
                "subscription_date": "2026-08-20",
                "effective_from": "2026-08-20",
                "effective_until": None,
                "timezone": "Asia/Shanghai",
            },
            "schedule_revisions": [
                {
                    "revision_id": revision_id,
                    "frequency": "monthly",
                    "subscription_date": "2026-08-20",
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
