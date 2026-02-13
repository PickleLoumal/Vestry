"""
Transaction Parse Service.

Parses natural language into structured transaction data using LLM.
Maximizes reuse: output is ready for the existing create_transaction API.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.logging import get_logger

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


class TransactionParseService:
    """
    Parses natural language into TransactionCreateRequest-ready structure.

    Uses LLM to extract type, amount, description, date, category, account hint.
    Resolves account hint to id via fuzzy matching against ledger accounts.
    """

    def __init__(
        self,
        llm: AsyncLLMClient | None = None,
    ) -> None:
        self._llm = llm or AsyncLLMClient()

    async def parse(
        self,
        text: str,
        ledger_id: str | None = None,
    ) -> dict[str, Any]:
        """
        Parse natural language into structured transaction data.

        Args:
            text: User input, e.g. "午饭80" or "收到工资20000"
            ledger_id: Optional ledger scope for account/category matching.

        Returns:
            Dict with: type, amount, description, date, source_account_id,
            category_name, confidence. Ready for create API when source_account_id
            is set.
        """
        repo = LedgerTransactionRepository(ledger_id=ledger_id)
        accounts_data = await repo.get_all_accounts()
        categories_data = await repo.get_categories()

        account_names = [a.get("name", "") for a in accounts_data if a.get("name")]
        category_names = [c.get("name", "") for c in categories_data if c.get("name")]

        today_iso = date.today().isoformat()

        system = (
            "You are a bookkeeping assistant. Extract transaction details from the user's message. "
            "Return ONLY valid JSON, no markdown or explanation. "
            f"Available account names: {account_names}. "
            f"Available categories: {category_names}. "
            f"Default date is today: {today_iso}. "
            "User may write in Chinese or English. "
            "Types: expense (支出), income (收入), transfer (转账). "
            "For source_account_hint: pick the best matching account name, or null if unclear."
        )

        schema = """
{
  "type": "expense" | "income" | "transfer",
  "amount": <positive number>,
  "description": "<short description>",
  "date": "YYYY-MM-DD",
  "category_name": "<from list or null>",
  "source_account_hint": "<account name from list or null>"
}"""

        user_msg = f"Extract transaction from: \"{text}\"\n\nReturn JSON:\n{schema}"

        content = await self._llm.chat(
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user_msg}],
            max_tokens=256,
            temperature=0.1,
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
                "category_name": None,
                "confidence": 0.0,
            }

        tx_type = raw.get("type", "expense")
        if tx_type not in ("expense", "income", "transfer"):
            tx_type = "expense"
        amount = float(raw.get("amount") or 0)
        description = str(raw.get("description") or text)[:500]
        date_str = raw.get("date") or today_iso
        category_name = raw.get("category_name") or None
        if category_name and category_name.strip():
            category_name = category_name.strip()[:100]
        else:
            category_name = None

        hint = raw.get("source_account_hint")
        source_account_id = _fuzzy_match_account(hint, accounts_data) if hint else None

        logger.info(
            "transaction_parsed",
            type=tx_type,
            amount=amount,
            source_resolved=source_account_id is not None,
        )

        return {
            "type": tx_type,
            "amount": amount,
            "description": description,
            "date": date_str,
            "source_account_id": source_account_id,
            "category_name": category_name,
            "confidence": 0.9 if source_account_id else 0.7,
        }
