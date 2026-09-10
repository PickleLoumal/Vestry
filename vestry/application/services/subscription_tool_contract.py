"""One entity per subscription proposal, sharing REST command field contracts."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_core import PydanticCustomError

from vestry.presentation.schemas.subscriptions import (
    SubscriptionCreateFields,
    SubscriptionUpdateFields,
)


class SubscriptionCreateChange(SubscriptionCreateFields):
    action: Literal["create"]
    # Tool intake requires explicit decisions even where REST has defaults.
    category_id: str | None
    tags: list[str]
    auto_post: bool = Field(strict=True)


class SubscriptionUpdateChange(SubscriptionUpdateFields):
    action: Literal["update"]
    subscription_id: UUID


class SubscriptionDeleteChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["delete"]
    subscription_id: UUID


SubscriptionChange = Annotated[
    SubscriptionCreateChange | SubscriptionUpdateChange | SubscriptionDeleteChange,
    Field(discriminator="action"),
]


class SubscriptionProposalArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: date
    changes: list[SubscriptionChange] = Field(min_length=1, max_length=10)

    @field_validator("changes")
    @classmethod
    def one_change_per_subscription(cls, changes):
        ids = [
            item.subscription_id for item in changes if hasattr(item, "subscription_id")
        ]
        if len(ids) != len(set(ids)):
            raise PydanticCustomError(
                "duplicate_subscription",
                "Combine all changes to the same subscription in one update item",
            )
        return changes
