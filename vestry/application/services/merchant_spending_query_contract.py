"""Opaque continuation contract for canonical merchant-spending rankings."""

from __future__ import annotations

import base64
import binascii
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MerchantSpendingCursor(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    version: Literal[1]
    after_currency: str = Field(pattern=r"^[A-Z]{3}$")
    after_rank: int = Field(ge=1)
    after_merchant_key: str = Field(min_length=1)
    query_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


def encode_merchant_spending_cursor(
    *,
    after_currency: str,
    after_rank: int,
    after_merchant_key: str,
    query_fingerprint: str,
    source_revision: str,
) -> str:
    payload = MerchantSpendingCursor(
        version=1,
        after_currency=after_currency,
        after_rank=after_rank,
        after_merchant_key=after_merchant_key,
        query_fingerprint=query_fingerprint,
        source_revision=source_revision,
    ).model_dump(mode="json")
    encoded = base64.urlsafe_b64encode(
        json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    ).decode("ascii")
    return encoded.rstrip("=")


def decode_merchant_spending_cursor(cursor: str) -> MerchantSpendingCursor:
    normalized = str(cursor or "").strip()
    if not normalized:
        raise ValueError("merchant spending cursor is empty")
    try:
        padding = "=" * (-len(normalized) % 4)
        raw = base64.b64decode(
            normalized + padding,
            altchars=b"-_",
            validate=True,
        )
        payload = json.loads(raw.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(
            "cursor must be an opaque cursor returned by this tool"
        ) from exc
    return MerchantSpendingCursor.model_validate(payload)


__all__ = [
    "MerchantSpendingCursor",
    "decode_merchant_spending_cursor",
    "encode_merchant_spending_cursor",
]
