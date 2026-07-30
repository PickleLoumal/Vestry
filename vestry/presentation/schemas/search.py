"""API contracts for global search."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

GlobalSearchEntity = Literal[
    "goal",
    "subscription",
    "account",
    "chat_session",
    "transaction",
    "memory",
    "dream",
    "installment",
]


class GlobalSearchInstallmentProgress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    installments_paid: int = Field(ge=0)
    installments_total: int = Field(gt=0)
    paid_amount: float = Field(ge=0)
    remaining_amount: float = Field(ge=0)
    currency: str


class GlobalSearchItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity: GlobalSearchEntity
    id: str
    title: str
    subtitle: str | None = None
    amount: float | None = None
    currency: str | None = None
    installment_progress: GlobalSearchInstallmentProgress | None = None
    updated_at: datetime | None = None
    score: float = Field(ge=0)


class GlobalSearchGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity: GlobalSearchEntity
    items: list[GlobalSearchItem]


class GlobalSearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    groups: list[GlobalSearchGroup]
    unavailable_entities: list[GlobalSearchEntity] = Field(default_factory=list)
