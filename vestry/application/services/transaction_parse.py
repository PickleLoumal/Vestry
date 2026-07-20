"""
Transaction Parse Service.

Parses natural language into structured transaction data using LLM.
Maximizes reuse: output is ready for the existing create_transaction API.
"""

from __future__ import annotations

import json
import re
from typing import Any

from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.logging import get_logger
from vestry.runtime.model_routing import ModelSlot, open_llm, resolve_binding

logger = get_logger(__name__)


def _parse_json_from_llm(text: str) -> dict[str, Any]:
    """Parse JSON from LLM output with fallbacks."""
    if not text or not text.strip():
        return {}
    # Strip markdown code blocks
    clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE)
    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", text, flags=re.S)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass
    return {}


def _fuzzy_match_account(hint: str, accounts: list[dict[str, Any]]) -> str | None:
    """Match source_account_hint to an account by name. Returns account id or None."""
    if not hint or not accounts:
        return None
    hint_lower = hint.strip().lower()
    for acc in accounts:
        name = (acc.get("name") or "").strip().lower()
        if hint_lower == name or hint_lower in name or name in hint_lower:
            return acc.get("id")
    # First account as fallback for expense (e.g. "Cash")
    if accounts and hint_lower in ("现金", "cash", "現金"):
        return accounts[0].get("id")
    return None


def _resolve_category_identity(
    raw: dict[str, Any],
    categories: list[dict[str, Any]],
) -> tuple[str | None, str | None, str | None]:
    by_id = {
        str(category.get("id")): category
        for category in categories
        if category.get("id")
    }
    by_path = {
        str(category.get("full_path")).strip().lower(): category
        for category in categories
        if category.get("full_path")
    }

    name_index: dict[str, list[dict[str, Any]]] = {}
    for category in categories:
        name = str(category.get("name") or "").strip()
        if not name:
            continue
        name_index.setdefault(name.lower(), []).append(category)

    raw_id = str(raw.get("category_id") or "").strip()
    if raw_id and raw_id in by_id:
        category = by_id[raw_id]
        return (
            str(category.get("id")),
            str(category.get("name") or ""),
            str(category.get("full_path") or category.get("name") or ""),
        )

    raw_path = str(raw.get("category_path") or "").strip().lower()
    if raw_path and raw_path in by_path:
        category = by_path[raw_path]
        return (
            str(category.get("id")),
            str(category.get("name") or ""),
            str(category.get("full_path") or category.get("name") or ""),
        )

    raw_name = str(raw.get("category_name") or "").strip().lower()
    if raw_name and raw_name in name_index and len(name_index[raw_name]) == 1:
        category = name_index[raw_name][0]
        return (
            str(category.get("id")),
            str(category.get("name") or ""),
            str(category.get("full_path") or category.get("name") or ""),
        )

    return None, None, None


class TransactionParseService:
    """
    Parses natural language into TransactionCreateRequest-ready structure.

    Uses LLM to extract type, amount, description, date, category, account hint.
    Resolves account hint to id via fuzzy matching against the canonical account list.
    """

    def __init__(
        self,
        llm: AsyncLLMClient | None = None,
    ) -> None:
        # When ``llm`` is omitted, ``parse`` opens the slot-resolved client.
        self._llm = llm

    async def parse(
        self,
        text: str,
    ) -> dict[str, Any]:
        """
        Parse natural language into structured transaction data.

        Args:
            text: User input, e.g. "午饭80" or "收到工资20000"

        Returns:
            Dict with: type, amount, description, date, source_account_id,
            category_id, category_name, category_path, confidence. Ready for
            create API when source_account_id is set.
        """
        if self._llm is None:
            llm, binding = open_llm(ModelSlot.TRANSACTION_PARSE)
        else:
            # Injected client (tests) still uses the slot-resolved model id.
            llm = self._llm
            binding = resolve_binding(ModelSlot.TRANSACTION_PARSE)

        owns_llm = self._llm is None
        try:
            return await self._parse_with_llm(
                text=text,
                llm=llm,
                model=binding.model,
            )
        finally:
            if owns_llm:
                await llm.close()

    async def _parse_with_llm(
        self,
        *,
        text: str,
        llm: AsyncLLMClient,
        model: str,
    ) -> dict[str, Any]:
        repo = LedgerTransactionRepository()
        accounts_data = await repo.get_all_accounts()
        categories_data = await repo.get_categories()

        account_names = [a.get("name", "") for a in accounts_data if a.get("name")]
        category_options = [
            {
                "id": c.get("id"),
                "name": c.get("name"),
                "path": c.get("full_path") or c.get("name"),
            }
            for c in categories_data
            if c.get("id") and c.get("name")
        ]

        today_iso = ledger_business_date().isoformat()

        system = (
            "You are a bookkeeping assistant. "
            "Extract transaction details from the user's message. "
            "Return ONLY valid JSON, no markdown or explanation. "
            f"Available account names: {account_names}. "
            f"Available categories (id, name, path): {category_options}. "
            f"Default date is today: {today_iso}. "
            "User may write in Chinese or English. "
            "Types: expense (支出), income (收入), transfer (转账). "
            "source_account_hint: paying / outflow account "
            "(支出划出; 收入时为收款账户). "
            "For transfer: source = money leaves (转出); "
            "destination_account_hint = money enters (转入, e.g. 卡). "
            "For expense/income set destination_account_hint to null. "
            "Use names from the account list; null if unclear."
        )

        schema = """
{
  "type": "expense" | "income" | "transfer",
  "amount": <positive number>,
  "description": "<short description>",
  "date": "YYYY-MM-DD",
  "category_id": "<category id from list or null>",
  "source_account_hint": "<account name from list or null>",
  "destination_account_hint": "<transfer: receive acct from list; else null>"
}"""

        user_msg = f"Extract transaction from: \"{text}\"\n\nReturn JSON:\n{schema}"

        from vestry.infrastructure.ai_usage import ai_usage_scope

        with ai_usage_scope(scenario="transaction_parse"):
            content = await llm.chat(
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_msg},
                ],
                max_tokens=256,
                temperature=0.1,
                model=model,
            )

        raw = _parse_json_from_llm(content)
        if not raw:
            logger.warning("transaction_parse_empty_json", text_preview=text[:50])
            return {
                "type": "expense",
                "amount": 0.0,
                "description": text[:100],
                "date": today_iso,
                "source_account_id": None,
                "destination_account_id": None,
                "category_id": None,
                "category_name": None,
                "category_path": None,
                "confidence": 0.0,
            }

        tx_type = raw.get("type", "expense")
        if tx_type not in ("expense", "income", "transfer"):
            tx_type = "expense"
        amount = float(raw.get("amount") or 0)
        description = str(raw.get("description") or text)[:500]
        date_str = raw.get("date") or today_iso
        category_id, category_name, category_path = _resolve_category_identity(
            raw,
            categories_data,
        )

        hint = raw.get("source_account_hint")
        source_account_id = _fuzzy_match_account(hint, accounts_data) if hint else None

        destination_account_id = None
        if tx_type == "transfer":
            dest_hint = raw.get("destination_account_hint")
            if dest_hint:
                destination_account_id = _fuzzy_match_account(dest_hint, accounts_data)

        both_for_transfer = (
            tx_type != "transfer"
            or (source_account_id is not None and destination_account_id is not None)
        )
        conf = 0.9 if (source_account_id and both_for_transfer) else 0.7
        if tx_type == "transfer" and source_account_id and not destination_account_id:
            conf = min(conf, 0.75)

        logger.info(
            "transaction_parsed",
            type=tx_type,
            amount=amount,
            source_resolved=source_account_id is not None,
            destination_resolved=destination_account_id is not None,
        )

        return {
            "type": tx_type,
            "amount": amount,
            "description": description,
            "date": date_str,
            "source_account_id": source_account_id,
            "destination_account_id": destination_account_id,
            "category_id": category_id,
            "category_name": category_name,
            "category_path": category_path,
            "confidence": conf,
        }
