"""
Firefly III Transaction Repository.

Implements ITransactionRepository using Firefly III API.
"""

from __future__ import annotations

import os
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from dotenv import load_dotenv

from vestry.domain.entities import Transaction
from vestry.domain.entities.transaction import TransactionType
from vestry.logging import get_logger

try:
    from opentelemetry import trace
    OTEL_AVAILABLE = True
except ImportError:
    OTEL_AVAILABLE = False

logger = get_logger(__name__)


class FireflyTransactionRepository:
    """
    Repository for fetching transactions from Firefly III.

    Implements ITransactionRepository protocol.
    """

    def __init__(
        self,
        api_url: str | None = None,
        api_token: str | None = None,
        timeout: float = 15.0,
    ) -> None:
        """
        Initialize the Firefly repository.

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
                "firefly_repo_missing_config",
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
        headers = {
            "Authorization": f"Bearer {self._api_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

        if OTEL_AVAILABLE:
            try:
                span = trace.get_current_span()
                span_ctx = span.get_span_context()
                if span_ctx.is_valid:
                    # Standard W3C traceparent is handled by auto-instrumentation,
                    # but user requested explicit X-Trace-Id injection for correlation visibility.
                    trace_id_hex = format(span_ctx.trace_id, "032x")
                    headers["X-Trace-Id"] = trace_id_hex
            except Exception:
                pass

        return headers

    async def get_all(
        self,
        limit: int = 500,
        max_pages: int = 20,
    ) -> list[Transaction]:
        """Fetch all transactions with pagination."""
        results: list[Transaction] = []
        page = 1

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            while page <= max_pages:
                url = f"{self._api_url}/api/v1/transactions?limit={limit}&page={page}"
                response = await client.get(url, headers=self._headers)

                if response.status_code != 200:
                    logger.error(
                        "firefly_fetch_failed",
                        status_code=response.status_code,
                        page=page,
                    )
                    break

                data = response.json().get("data", [])
                if not data:
                    break

                results.extend(self._map_transactions(data))
                page += 1

        return results

    async def get_by_date_range(
        self,
        start_date: date,
        end_date: date,
    ) -> list[Transaction]:
        """Fetch transactions within a date range."""
        results: list[Transaction] = []

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            url = (
                f"{self._api_url}/api/v1/transactions"
                f"?start={start_date.isoformat()}&end={end_date.isoformat()}"
            )
            response = await client.get(url, headers=self._headers)

            if response.status_code == 200:
                data = response.json().get("data", [])
                results = self._map_transactions(data)

        return results

    async def get_page(
        self,
        page: int,
        limit: int = 50,
    ) -> tuple[list[Transaction], int]:
        """Fetch a single page of transactions."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            url = f"{self._api_url}/api/v1/transactions?limit={limit}&page={page}"
            response = await client.get(url, headers=self._headers)

            if response.status_code != 200:
                msg = f"Firefly fetch failed {response.status_code}: {response.text}"
                raise RuntimeError(msg)

            json_data = response.json()
            data = json_data.get("data", [])
            total = json_data.get("meta", {}).get("pagination", {}).get("total", 0)

            return self._map_transactions(data), total

    async def get_raw_page(self, page: int = 1, limit: int = 50) -> dict[str, Any]:
        """Fetch raw Firefly API response for a page."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            url = f"{self._api_url}/api/v1/transactions?limit={limit}&page={page}"
            response = await client.get(url, headers=self._headers)

            if response.status_code != 200:
                msg = f"Firefly fetch failed {response.status_code}: {response.text}"
                raise RuntimeError(msg)

            return response.json()

    async def get_account_balances(self) -> dict[str, dict[str, Any]]:
        """
        Fetch current balances for all asset and liability accounts.
        Returns dict: { account_name: { type, balance, currency } }
        """
        result = {}

        for acct_type in ["asset", "liabilities"]:
            accounts = await self._fetch_accounts_by_type(acct_type)
            for acc in accounts:
                attrs = acc.get("attributes", {})
                name = attrs.get("name", "Unknown")
                balance = float(attrs.get("current_balance", 0) or 0)
                currency = attrs.get("currency_code", "HKD")
                result[name] = {
                    "type": acct_type,
                    "balance": balance,
                    "currency": currency,
                }

        return result

    async def _fetch_accounts_by_type(self, account_type: str) -> list[dict[str, Any]]:
        """Fetch all accounts of a given type."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            url = f"{self._api_url}/api/v1/accounts?type={account_type}&limit=100"
            response = await client.get(url, headers=self._headers)

            if response.status_code != 200:
                logger.error(
                    "firefly_accounts_fetch_failed",
                    status_code=response.status_code,
                    account_type=account_type,
                )
                return []

            return response.json().get("data", [])

    async def get_account_by_id(self, account_id: str) -> dict[str, Any] | None:
        """
        Fetch a single account by ID.
        
        Args:
            account_id: Firefly III account ID.
            
        Returns:
            Account data dict or None if not found.
        """
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            url = f"{self._api_url}/api/v1/accounts/{account_id}"
            response = await client.get(url, headers=self._headers)

            if response.status_code == 200:
                return response.json().get("data")
            elif response.status_code == 404:
                logger.warning(
                    "firefly_account_not_found",
                    account_id=account_id,
                )
                return None
            else:
                logger.error(
                    "firefly_account_fetch_failed",
                    status_code=response.status_code,
                    account_id=account_id,
                )
                return None

    async def update_account(
        self,
        account_id: str,
        name: str | None = None,
        currency_code: str | None = None,
        account_role: str | None = None,
        include_net_worth: bool | None = None,
        notes: str | None = None,
    ) -> dict[str, Any] | None:
        """
        Update an account in Firefly III.
        
        Args:
            account_id: Firefly III account ID.
            name: New account name (optional).
            currency_code: New currency code (optional).
            account_role: New account role (optional).
            include_net_worth: Whether to include in net worth calculation (optional).
            notes: Account notes (optional).
            
        Returns:
            Updated account data dict or None if update failed.
        """
        # Build update payload with only provided fields
        payload: dict[str, Any] = {}
        
        if name is not None:
            payload["name"] = name
        if currency_code is not None:
            payload["currency_code"] = currency_code
        if account_role is not None:
            payload["account_role"] = account_role
        if include_net_worth is not None:
            payload["include_net_worth"] = include_net_worth
        if notes is not None:
            payload["notes"] = notes

        if not payload:
            logger.warning(
                "firefly_account_update_no_fields",
                account_id=account_id,
            )
            return None

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            url = f"{self._api_url}/api/v1/accounts/{account_id}"
            response = await client.put(url, headers=self._headers, json=payload)

            if response.status_code == 200:
                logger.info(
                    "firefly_account_updated",
                    account_id=account_id,
                    updated_fields=list(payload.keys()),
                )
                return response.json().get("data")
            else:
                logger.error(
                    "firefly_account_update_failed",
                    status_code=response.status_code,
                    account_id=account_id,
                    response_text=response.text[:200],
                )
                return None

    def _map_transactions(self, data: list[dict[str, Any]]) -> list[Transaction]:
        """Map Firefly API response to Transaction entities."""
        transactions: list[Transaction] = []

        for item in data:
            attrs = item.get("attributes", {})
            group_type = attrs.get("type", "")

            legs = attrs.get("transactions", [])

            for leg in legs:
                # Prefer type from the leg/split itself, fall back to group type
                raw_type = leg.get("type") or group_type

                tx_type = self._map_transaction_type(raw_type)
                tx_date = self._parse_date(leg.get("date") or attrs.get("date"))

                # Robust extraction of account names (matching legacy adapter logic)
                source_name = (
                    leg.get("source_name")
                    or leg.get("source_iban")
                    or str(leg.get("source_id") or "")
                )
                dest_name = (
                    leg.get("destination_name")
                    or leg.get("destination_iban")
                    or str(leg.get("destination_id") or "")
                )

                # Robust description extraction with fallbacks
                description = (
                    leg.get("description")
                    or attrs.get("description")
                    or raw_type
                    or "txn"
                )

                # Robust amount normalization
                amount = self._normalize_amount(leg.get("amount", 0))

                transactions.append(
                    Transaction(
                        id=str(item.get("id", "")),
                        amount=amount,
                        currency=leg.get("currency_code", "USD"),
                        transaction_type=tx_type,
                        date=tx_date,
                        description=description,
                        category=leg.get("category_name"),
                        source_account=source_name,
                        destination_account=dest_name,
                        source_type=leg.get("source_type"),
                        destination_type=leg.get("destination_type"),
                        tags=leg.get("tags", []),
                        external_id=leg.get("external_id"),
                    )
                )

        return transactions

    def _map_transaction_type(self, firefly_type: str) -> TransactionType:
        """Map Firefly transaction type to domain TransactionType."""
        t_lower = firefly_type.lower()
        mapping = {
            "withdrawal": TransactionType.EXPENSE,
            "deposit": TransactionType.INCOME,
            "transfer": TransactionType.TRANSFER,
            "opening balance": TransactionType.TRANSFER,
            "reconciliation": TransactionType.TRANSFER,
        }

        if t_lower not in mapping:
            logger.debug(
                "firefly_unknown_transaction_type",
                firefly_type=firefly_type,
                default="EXPENSE",
            )

        return mapping.get(t_lower, TransactionType.EXPENSE)

    def _normalize_amount(self, raw: str | float | int | Decimal | None) -> Decimal:
        """
        Normalize amount to Decimal with error handling.

        Matches legacy _normalize_amount logic from beancount_adapter.py.
        """
        try:
            return Decimal(str(raw))
        except (InvalidOperation, TypeError, ValueError):
            return Decimal("0")

    def _parse_date(self, date_str: str | None) -> date:
        """Parse date string to date object."""
        if not date_str:
            return date(1970, 1, 1)
        try:
            from datetime import datetime

            return datetime.fromisoformat(date_str.replace("Z", "+00:00")).date()
        except (ValueError, AttributeError):
            return date(1970, 1, 1)
