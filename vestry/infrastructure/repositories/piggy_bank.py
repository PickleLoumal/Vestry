"""
Firefly III Piggy Bank Repository.

Implements IPiggyBankRepository using Firefly III API.
"""

from __future__ import annotations

import os
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from dotenv import load_dotenv

from vestry.domain.entities import PiggyBank, PiggyBankEvent
from vestry.logging import get_logger

logger = get_logger(__name__)


class FireflyPiggyBankRepository:
    """
    Repository for managing piggy banks via Firefly III API.

    Implements IPiggyBankRepository protocol.
    """

    def __init__(
        self,
        api_url: str | None = None,
        api_token: str | None = None,
        timeout: float = 15.0,
    ) -> None:
        """
        Initialize the Firefly piggy bank repository.

        Args:
            api_url: Firefly API URL. If not provided, reads from env.
            api_token: Firefly API token. If not provided, reads from env.
            timeout: HTTP request timeout in seconds.
        """
        self._load_env()
        self._api_url = (api_url or os.getenv("FIREFLY_API_URL", "")).rstrip("/")
        self._api_token = api_token or os.getenv("FIREFLY_API_TOKEN", "")
        self._timeout = timeout

        if not self._api_url or not self._api_token:
            logger.warning(
                "piggy_bank_repo_missing_config",
                missing_url=not bool(self._api_url),
                missing_token=not bool(self._api_token),
            )

    def _load_env(self) -> None:
        """Load environment variables from config files."""
        config_dir = os.path.join(os.path.dirname(__file__), "..", "..", "..", "config")
        env_local = os.path.join(config_dir, ".env.local")
        env_headless = os.path.join(config_dir, "firefly-headless.env")

        if os.path.exists(env_local):
            load_dotenv(env_local)
        if os.path.exists(env_headless):
            load_dotenv(env_headless)

        # Polyfill FIREFLY_API_URL from APP_URL if missing
        if not os.getenv("FIREFLY_API_URL") and os.getenv("APP_URL"):
            os.environ["FIREFLY_API_URL"] = os.getenv("APP_URL", "")

    @property
    def _headers(self) -> dict[str, str]:
        """Get HTTP headers for API requests."""
        return {
            "Authorization": f"Bearer {self._api_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    # =========================================================================
    # Read Operations
    # =========================================================================

    async def get_all(self) -> list[PiggyBank]:
        """Fetch all piggy banks."""
        piggy_banks: list[PiggyBank] = []

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            url = f"{self._api_url}/api/v1/piggy-banks?limit=100"
            response = await client.get(url, headers=self._headers)

            if response.status_code == 200:
                data = response.json().get("data", [])
                piggy_banks = [self._map_piggy_bank(item) for item in data]
                logger.info(
                    "piggy_banks_fetched",
                    count=len(piggy_banks),
                )
            else:
                logger.error(
                    "piggy_banks_fetch_failed",
                    status_code=response.status_code,
                    response_text=response.text[:200],
                )

        return piggy_banks

    async def get_by_id(self, piggy_bank_id: str) -> PiggyBank | None:
        """Fetch a single piggy bank by ID."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            url = f"{self._api_url}/api/v1/piggy-banks/{piggy_bank_id}"
            response = await client.get(url, headers=self._headers)

            if response.status_code == 200:
                data = response.json().get("data")
                if data:
                    return self._map_piggy_bank(data)
            elif response.status_code == 404:
                logger.warning(
                    "piggy_bank_not_found",
                    piggy_bank_id=piggy_bank_id,
                )
            else:
                logger.error(
                    "piggy_bank_fetch_failed",
                    status_code=response.status_code,
                    piggy_bank_id=piggy_bank_id,
                )

        return None

    async def get_by_account(self, account_id: str) -> list[PiggyBank]:
        """Fetch all piggy banks linked to an account."""
        piggy_banks: list[PiggyBank] = []

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            url = f"{self._api_url}/api/v1/accounts/{account_id}/piggy-banks"
            response = await client.get(url, headers=self._headers)

            if response.status_code == 200:
                data = response.json().get("data", [])
                piggy_banks = [self._map_piggy_bank(item) for item in data]
            else:
                logger.error(
                    "piggy_banks_by_account_fetch_failed",
                    status_code=response.status_code,
                    account_id=account_id,
                )

        return piggy_banks

    async def get_events(self, piggy_bank_id: str) -> list[PiggyBankEvent]:
        """Get the history of events for a piggy bank."""
        events: list[PiggyBankEvent] = []

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            url = f"{self._api_url}/api/v1/piggy-banks/{piggy_bank_id}/events"
            response = await client.get(url, headers=self._headers)

            if response.status_code == 200:
                data = response.json().get("data", [])
                events = [self._map_event(item, piggy_bank_id) for item in data]
            else:
                logger.error(
                    "piggy_bank_events_fetch_failed",
                    status_code=response.status_code,
                    piggy_bank_id=piggy_bank_id,
                )

        return events

    # =========================================================================
    # Write Operations
    # =========================================================================

    async def create(
        self,
        name: str,
        account_id: str,
        target_amount: Decimal | None = None,
        current_amount: Decimal | None = None,
        start_date: date | None = None,
        target_date: date | None = None,
        notes: str | None = None,
        object_group_title: str | None = None,
    ) -> PiggyBank | None:
        """Create a new piggy bank."""
        payload: dict[str, Any] = {
            "name": name,
            "account_id": str(account_id),
        }

        if target_amount is not None:
            payload["target_amount"] = str(target_amount)
        if current_amount is not None:
            payload["current_amount"] = str(current_amount)
        if start_date is not None:
            payload["start_date"] = start_date.isoformat()
        if target_date is not None:
            payload["target_date"] = target_date.isoformat()
        if notes is not None:
            payload["notes"] = notes
        if object_group_title is not None:
            payload["object_group_title"] = object_group_title

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            url = f"{self._api_url}/api/v1/piggy-banks"
            response = await client.post(url, headers=self._headers, json=payload)

            if response.status_code in (200, 201):
                data = response.json().get("data")
                if data:
                    piggy_bank = self._map_piggy_bank(data)
                    logger.info(
                        "piggy_bank_created",
                        piggy_bank_id=piggy_bank.id,
                        name=name,
                    )
                    return piggy_bank
            else:
                logger.error(
                    "piggy_bank_create_failed",
                    status_code=response.status_code,
                    response_text=response.text[:500],
                )

        return None

    async def update(
        self,
        piggy_bank_id: str,
        name: str | None = None,
        target_amount: Decimal | None = None,
        current_amount: Decimal | None = None,
        start_date: date | None = None,
        target_date: date | None = None,
        notes: str | None = None,
        active: bool | None = None,
        object_group_title: str | None = None,
    ) -> PiggyBank | None:
        """Update an existing piggy bank."""
        payload: dict[str, Any] = {}

        if name is not None:
            payload["name"] = name
        if target_amount is not None:
            payload["target_amount"] = str(target_amount)
        if current_amount is not None:
            payload["current_amount"] = str(current_amount)
        if start_date is not None:
            payload["start_date"] = start_date.isoformat()
        if target_date is not None:
            payload["target_date"] = target_date.isoformat()
        if notes is not None:
            payload["notes"] = notes
        if active is not None:
            payload["active"] = active
        if object_group_title is not None:
            payload["object_group_title"] = object_group_title

        if not payload:
            logger.warning(
                "piggy_bank_update_no_fields",
                piggy_bank_id=piggy_bank_id,
            )
            return None

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            url = f"{self._api_url}/api/v1/piggy-banks/{piggy_bank_id}"
            response = await client.put(url, headers=self._headers, json=payload)

            if response.status_code == 200:
                data = response.json().get("data")
                if data:
                    piggy_bank = self._map_piggy_bank(data)
                    logger.info(
                        "piggy_bank_updated",
                        piggy_bank_id=piggy_bank_id,
                        updated_fields=list(payload.keys()),
                    )
                    return piggy_bank
            else:
                logger.error(
                    "piggy_bank_update_failed",
                    status_code=response.status_code,
                    piggy_bank_id=piggy_bank_id,
                    response_text=response.text[:200],
                )

        return None

    async def delete(self, piggy_bank_id: str) -> bool:
        """Delete a piggy bank."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            url = f"{self._api_url}/api/v1/piggy-banks/{piggy_bank_id}"
            response = await client.delete(url, headers=self._headers)

            if response.status_code == 204:
                logger.info(
                    "piggy_bank_deleted",
                    piggy_bank_id=piggy_bank_id,
                )
                return True
            else:
                logger.error(
                    "piggy_bank_delete_failed",
                    status_code=response.status_code,
                    piggy_bank_id=piggy_bank_id,
                )
                return False

    async def add_money(
        self,
        piggy_bank_id: str,
        amount: Decimal,
    ) -> PiggyBank | None:
        """
        Add money to a piggy bank.

        Uses Firefly III's piggy bank event endpoint to add money.
        """
        # Fetch current piggy bank to get the current amount
        current = await self.get_by_id(piggy_bank_id)
        if current is None:
            return None

        new_amount = current.current_amount + amount
        return await self.update(piggy_bank_id, current_amount=new_amount)

    async def remove_money(
        self,
        piggy_bank_id: str,
        amount: Decimal,
    ) -> PiggyBank | None:
        """
        Remove money from a piggy bank.

        Uses Firefly III's piggy bank update to decrease the amount.
        """
        # Fetch current piggy bank to get the current amount
        current = await self.get_by_id(piggy_bank_id)
        if current is None:
            return None

        new_amount = max(Decimal("0"), current.current_amount - amount)
        return await self.update(piggy_bank_id, current_amount=new_amount)

    # =========================================================================
    # Mapping Helpers
    # =========================================================================

    def _map_piggy_bank(self, data: dict[str, Any]) -> PiggyBank:
        """Map Firefly API response to PiggyBank entity."""
        attrs = data.get("attributes", {})

        return PiggyBank(
            id=str(data.get("id", "")),
            name=attrs.get("name", ""),
            account_id=str(attrs.get("account_id", "")),
            account_name=attrs.get("account_name", ""),
            currency_code=attrs.get("currency_code", ""),
            current_amount=self._normalize_amount(attrs.get("current_amount")),
            target_amount=self._normalize_amount(attrs.get("target_amount")),
            percentage=self._safe_float(attrs.get("percentage")),
            left_to_save=self._normalize_amount(attrs.get("left_to_save")),
            save_per_month=self._normalize_amount(attrs.get("save_per_month")),
            start_date=self._parse_date(attrs.get("start_date")),
            target_date=self._parse_date(attrs.get("target_date")),
            notes=attrs.get("notes"),
            active=attrs.get("active", True),
            order=attrs.get("order", 0),
            object_group_id=attrs.get("object_group_id"),
            object_group_title=attrs.get("object_group_title"),
            created_at=self._parse_datetime(attrs.get("created_at")),
            updated_at=self._parse_datetime(attrs.get("updated_at")),
        )

    def _map_event(self, data: dict[str, Any], piggy_bank_id: str) -> PiggyBankEvent:
        """Map Firefly API response to PiggyBankEvent entity."""
        attrs = data.get("attributes", {})

        return PiggyBankEvent(
            id=str(data.get("id", "")),
            amount=self._normalize_amount(attrs.get("amount")),
            currency=attrs.get("currency_code", ""),
            date=self._parse_date(attrs.get("date")) or date(1970, 1, 1),
            piggy_bank_id=piggy_bank_id,
            piggy_bank_name=attrs.get("piggy_bank_name", ""),
            transaction_journal_id=attrs.get("transaction_journal_id"),
            created_at=self._parse_datetime(attrs.get("created_at")),
        )

    def _normalize_amount(self, raw: str | float | int | Decimal | None) -> Decimal:
        """Normalize amount to Decimal with error handling."""
        if raw is None:
            return Decimal("0")
        try:
            return Decimal(str(raw))
        except (InvalidOperation, TypeError, ValueError):
            return Decimal("0")

    def _safe_float(self, raw: Any) -> float | None:
        """Safely convert to float."""
        if raw is None:
            return None
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None

    def _parse_date(self, date_str: str | None) -> date | None:
        """Parse date string to date object."""
        if not date_str:
            return None
        try:
            from datetime import datetime

            return datetime.fromisoformat(date_str.replace("Z", "+00:00")).date()
        except (ValueError, AttributeError):
            return None

    def _parse_datetime(self, dt_str: str | None):
        """Parse datetime string to datetime object."""
        if not dt_str:
            return None
        try:
            from datetime import datetime

            return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            return None
