"""Stream model choices; use history only for fields the model leaves empty."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from pydantic_core import from_json

from vestry.application.services.bookkeeping_defaults import BookkeepingDefaultsService
from vestry.application.services.bookkeeping_defaults_contract import (
    validate_bookkeeping_defaults_result,
)
from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.tag_query import CANONICAL_LEDGER_TAGS
from vestry.logging import get_logger
from vestry.runtime.model_routing import ModelSlot, open_llm, resolve_binding

logger = get_logger(__name__)

_CONFIDENCE_ORDER = {"none": 0, "low": 1, "medium": 2, "high": 3}
_MODEL_ENRICHMENT_TIMEOUT_SECONDS = 30.0


def _canonical_suggested_tags(raw: object) -> list[str]:
    if not isinstance(raw, list):
        return []
    allowed = set(CANONICAL_LEDGER_TAGS)
    normalized: list[str] = []
    for value in raw:
        tag = str(value).strip()
        if tag in allowed and tag not in normalized:
            normalized.append(tag)
    return normalized[:1]


def _normalized_confidence(value: object, *, has_value: bool) -> str:
    if not has_value:
        return "none"
    normalized = str(value or "none").strip().lower()
    if normalized not in _CONFIDENCE_ORDER:
        return "none"
    return normalized


def _parse_json_object(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if text.startswith("```json"):
        text = text[7:]
    elif text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    try:
        parsed = json.loads(text.strip())
    except (json.JSONDecodeError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _overall_confidence(account_confidence: str, category_confidence: str) -> str:
    account_rank = _CONFIDENCE_ORDER.get(account_confidence, 0)
    category_rank = _CONFIDENCE_ORDER.get(category_confidence, 0)
    if account_rank >= 2 and category_rank >= 2:
        return "medium"
    if account_rank > 0 or category_rank > 0:
        return "low"
    return "none"


def _has_suggestions(fallback: dict[str, Any]) -> bool:
    """Return local suggestions immediately when the composer can display them."""
    return any(
        fallback.get(field)
        for field in (
            "top_account",
            "top_category",
            "suggested_tags",
            "suggested_title",
        )
    )


def _latency_bound_provider_options(provider: str) -> dict[str, Any]:
    """Use the fastest supported mode for optional suggestion enrichment."""
    if provider in {"glm", "qwen"}:
        return {"thinking": False}
    if provider == "deepseek":
        return {"thinking": True, "reasoning_effort": "low"}
    return {}


class TransactionDefaultsSuggestionService:
    """Stream model choices before applying historical fallback choices."""

    def __init__(
        self,
        *,
        deterministic_service: BookkeepingDefaultsService | None = None,
        llm: AsyncLLMClient | None = None,
        repository: LedgerTransactionRepository | None = None,
        model_timeout_seconds: float = _MODEL_ENRICHMENT_TIMEOUT_SECONDS,
    ) -> None:
        if model_timeout_seconds <= 0:
            raise ValueError("model_timeout_seconds must be positive")
        self._deterministic = deterministic_service or BookkeepingDefaultsService()
        self._llm = llm
        self._repository = repository or LedgerTransactionRepository()
        self._model_timeout_seconds = model_timeout_seconds

    async def _canonical_accounts(self, transaction_type: str) -> list[dict[str, Any]]:
        get_for_type = getattr(self._repository, "get_accounts_for_type", None)
        if callable(get_for_type):
            result = await get_for_type(transaction_type)
            rows = result.get("source_accounts", []) if isinstance(result, dict) else []
        else:
            rows = await self._repository.get_all_accounts()

        accounts = [
            {
                "id": str(row.get("id")),
                "name": str(row.get("name") or ""),
                "type": str(row.get("type") or row.get("account_type") or ""),
                "currency": str(row.get("currency_code") or row.get("currency") or ""),
            }
            for row in rows
            if row.get("id") and row.get("name")
        ]
        # Account choice is a payment habit, not a semantic category. Supply
        # actual usage so a short description need not identify a bank/card.
        history = await self._repository.get_all(
            limit=1000, max_pages=1, as_of=ledger_business_date()
        )
        by_id = {account["id"]: account for account in accounts}
        for account in accounts:
            account["usage_count"] = 0
            account["usage_score"] = 0.0
            account["category_usage"] = {}
        for index, transaction in enumerate(history):
            if transaction.transaction_type.value != transaction_type:
                continue
            account_id = (
                transaction.destination_account_id
                if transaction_type == "income"
                else transaction.source_account_id
            )
            account = by_id.get(str(account_id))
            if account is None:
                continue
            weight = 1.0 / (1.0 + index / 30.0)
            account["usage_count"] += 1
            account["usage_score"] += weight
            category_id = str(transaction.category_id or "")
            usage = account["category_usage"]
            usage[category_id] = usage.get(category_id, 0.0) + weight
        return sorted(
            accounts, key=lambda account: (-account["usage_score"], account["id"])
        )

    async def _canonical_categories(
        self, transaction_type: str
    ) -> list[dict[str, Any]]:
        if transaction_type == "transfer":
            return []
        rows = await self._repository.get_categories()
        return [
            {
                "id": str(row.get("id")),
                "name": str(row.get("name") or ""),
                "path": str(row.get("full_path") or row.get("name") or ""),
            }
            for row in rows
            if row.get("id")
            and row.get("name")
            and str(row.get("type") or "").strip().lower() == transaction_type
            and not (
                transaction_type == "expense" and row.get("is_budgetable") is False
            )
        ]

    @staticmethod
    def _prompt(
        *,
        query: str,
        amount: Decimal | str | float | int | None,
        transaction_type: str,
        accounts: list[dict[str, Any]],
        categories: list[dict[str, Any]],
        tags: list[str],
    ) -> list[dict[str, str]]:
        system = (
            "Suggest bookkeeping choices. Output only JSON, in schema order. "
            "Use supplied IDs/tags; choose the best option even if confidence "
            "is low. Null only if no option applies. Account: prefer an explicit name, "
            "then category_usage, then usage_score. Pick at most one tag. "
            "Title: short, same language, preserve who/occasion; remove amounts, "
            "dates and payment details. No explanation or second review."
        )
        payload = {
            "transaction": {
                "description": query,
                "amount": str(amount) if amount is not None else None,
                "type": transaction_type,
            },
            "canonical_accounts": accounts,
            "canonical_categories": categories,
            "allowed_tags": tags,
            "response_schema": {
                "category_id": "id|null",
                "category_confidence": "low|medium|high",
                "account_id": "id|null",
                "tags": ["zero or one allowed tag"],
                "suggested_title": "short line-item title or null",
                "account_confidence": "none | low | medium | high",
                "tag_confidence": "none | low | medium | high",
                "title_confidence": "none | low | medium | high",
            },
        }
        return [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": json.dumps(
                    payload, ensure_ascii=False, separators=(",", ":")
                ),
            },
        ]

    @staticmethod
    def _validated_result(
        *,
        raw: dict[str, Any],
        fallback: dict[str, Any],
        accounts: list[dict[str, Any]],
        categories: list[dict[str, Any]],
        allowed_tags: list[str],
        model_label: str = "Model",
        allow_fallback: bool = True,
    ) -> dict[str, Any] | None:
        accounts_by_id = {str(item["id"]): item for item in accounts}
        categories_by_id = {str(item["id"]): item for item in categories}
        allowed_tag_set = set(allowed_tags)

        raw_account_id = raw.get("account_id")
        raw_category_id = raw.get("category_id")
        account_id = str(raw_account_id).strip() if raw_account_id is not None else ""
        category_id = (
            str(raw_category_id).strip() if raw_category_id is not None else ""
        )
        raw_tags = raw.get("tags", [])
        if not isinstance(raw_tags, list):
            return None
        tags = [str(tag).strip() for tag in raw_tags if str(tag).strip()]

        if account_id and account_id not in accounts_by_id:
            return None
        if category_id and category_id not in categories_by_id:
            return None
        if len(tags) > 1 or any(tag not in allowed_tag_set for tag in tags):
            return None

        result = dict(fallback)
        account = accounts_by_id.get(account_id)
        category = categories_by_id.get(category_id)
        inferred_account = (
            allow_fallback and account is None and not account_id and bool(accounts)
        )
        if inferred_account:
            account = max(
                accounts,
                key=lambda item: (
                    item.get("category_usage", {}).get(category_id, 0),
                    item.get("usage_score", 0),
                ),
            )
            account_id = account["id"]
        result["top_account"] = (
            {
                "id": account_id,
                "name": account["name"],
                "count": 0,
                "score": None,
            }
            if account
            else None
        )
        result["top_category"] = (
            {
                "id": category_id,
                "name": category["name"],
                "path": category["path"],
                "count": 0,
                "score": None,
            }
            if category
            else None
        )
        result["top_accounts"] = [result["top_account"]] if account else []
        result["top_categories"] = [result["top_category"]] if category else []
        result["suggested_tags"] = tags
        for field, raw_field, has_value in (
            ("top_account_confidence", "account_confidence", bool(account)),
            ("top_category_confidence", "category_confidence", bool(category)),
            ("tag_confidence", "tag_confidence", bool(tags)),
        ):
            result[field] = _normalized_confidence(
                raw.get(raw_field), has_value=has_value
            )
        if inferred_account:
            result["top_account_confidence"] = "low"
        result["confidence"] = _overall_confidence(
            result["top_account_confidence"], result["top_category_confidence"]
        )
        raw_title = raw.get("suggested_title")
        title = str(raw_title).strip()[:80] if raw_title is not None else ""
        query = str(fallback.get("description_signal") or "").strip()
        result["suggested_title"] = (
            title if title.casefold() != query.casefold() else None
        )
        result["title_confidence"] = _normalized_confidence(
            raw.get("title_confidence"), has_value=bool(result["suggested_title"])
        )
        result["top_account_score"] = (
            result["top_account"].get("score") if result["top_account"] else None
        )
        result["top_category_score"] = (
            result["top_category"].get("score") if result["top_category"] else None
        )
        selected_scores = [
            score
            for score in (
                result["top_account_score"],
                result["top_category_score"],
            )
            if isinstance(score, int | float)
        ]
        result["overall_score"] = max(selected_scores) if selected_scores else None
        reason = str(raw.get("reason") or "").strip()
        result["summary"] = (
            reason[:240]
            if reason
            else f"{model_label} suggested canonical ledger defaults."
        )
        result["match_basis"] = "llm_rerank"
        result["match_strategy"] = "llm_rerank"
        result["candidate_source"] = "model_canonical"
        return result

    async def suggest(
        self,
        *,
        query: str,
        amount: Decimal | str | float | int | None = None,
        transaction_type: str,
        on_update: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        normalized_type = (transaction_type or "").strip().lower()
        if normalized_type not in {"expense", "income", "transfer"}:
            raise ValueError("transaction_type must be expense, income, or transfer")

        fallback = dict(
            await self._deterministic.suggest(
                query=query,
                amount=amount,
                transaction_type=normalized_type,
                as_of=ledger_business_date(),
            )
        )
        fallback["suggested_tags"] = _canonical_suggested_tags(
            fallback.get("suggested_tags")
        )
        if not fallback["suggested_tags"]:
            fallback["tag_confidence"] = "none"
        fallback = validate_bookkeeping_defaults_result(fallback)
        if normalized_type == "transfer":
            return fallback

        if self._llm is None:
            try:
                llm, binding = open_llm(
                    ModelSlot.TRANSACTION_DEFAULTS,
                    timeout=max(1, int(self._model_timeout_seconds)),
                )
            except RuntimeError:
                return fallback
            owns_llm = True
        else:
            # Injected client (tests) still uses the slot-resolved model id.
            llm = self._llm
            binding = resolve_binding(ModelSlot.TRANSACTION_DEFAULTS)
            owns_llm = False

        if not llm.enabled:
            if owns_llm:
                await llm.close()
            return fallback

        try:
            async with asyncio.timeout(self._model_timeout_seconds):
                accounts, categories = await asyncio.gather(
                    self._canonical_accounts(normalized_type),
                    self._canonical_categories(normalized_type),
                )
                allowed_tags = list(CANONICAL_LEDGER_TAGS)
                from vestry.infrastructure.ai_usage import ai_usage_scope

                def publish(raw: dict[str, Any]) -> None:
                    if on_update is None:
                        return
                    result = self._validated_result(
                        raw=raw,
                        fallback=fallback,
                        accounts=accounts,
                        categories=categories,
                        allowed_tags=allowed_tags,
                        model_label=binding.label,
                        allow_fallback=False,
                    )
                    if result is not None:
                        on_update(validate_bookkeeping_defaults_result(result))

                call_options = {
                    "messages": self._prompt(
                        query=query,
                        amount=amount,
                        transaction_type=normalized_type,
                        accounts=accounts,
                        categories=categories,
                        tags=allowed_tags,
                    ),
                    "max_tokens": 4096,
                    "temperature": 0.0,
                    "model": binding.model,
                    "provider_options": _latency_bound_provider_options(
                        binding.provider
                    ),
                }
                with ai_usage_scope(scenario="transaction_suggestions"):
                    if on_update is None:
                        content = await llm.chat(**call_options, json_mode=True)
                    else:
                        content = ""
                        async for delta in llm.chat_stream(**call_options):
                            content += delta
                            try:
                                partial = from_json(content, allow_partial=True)
                            except ValueError:
                                continue
                            if isinstance(partial, dict):
                                publish(partial)
                raw = _parse_json_object(content)
                if raw is None:
                    return fallback
                selected = (
                    self._validated_result(
                        raw=raw,
                        fallback=fallback,
                        accounts=accounts,
                        categories=categories,
                        allowed_tags=allowed_tags,
                        model_label=binding.label,
                    )
                    or fallback
                )
                return validate_bookkeeping_defaults_result(selected)
        except TimeoutError as exc:
            logger.warning(
                "transaction_defaults_model_timeout",
                transaction_type=normalized_type,
                provider=binding.provider,
                model=binding.model,
                timeout_seconds=self._model_timeout_seconds,
            )
            if _has_suggestions(fallback):
                return fallback
            raise TimeoutError(
                "Transaction suggestions timed out. Please retry."
            ) from exc
        except Exception as exc:
            logger.warning(
                "transaction_defaults_model_fallback",
                error=str(exc),
                transaction_type=normalized_type,
                provider=binding.provider,
                model=binding.model,
            )
            if _has_suggestions(fallback):
                return fallback
            raise RuntimeError("Transaction suggestions could not be loaded.") from exc
        finally:
            if owns_llm:
                await llm.close()
