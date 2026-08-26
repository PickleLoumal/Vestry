"""Safe model-assisted defaults for the manual transaction form.

The deterministic bookkeeping matcher supplies history evidence and remains the
fallback. When that matcher already returns high-confidence account + category
defaults, the LLM rerank is skipped. Otherwise the model may only select
canonical account/category IDs and canonical ledger tags; model output never
becomes an unconstrained ledger write.
"""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from typing import Any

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
_MODEL_ENRICHMENT_TIMEOUT_SECONDS = 3.0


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
    # A fast semantic pass is useful as a default, not authoritative enough to
    # silently claim high confidence in a financial write.
    return "medium" if normalized == "high" else normalized


def _retained_confidence(value: object, *, has_value: bool) -> str:
    """Preserve a deterministic fallback confidence verbatim (no downgrade)."""
    if not has_value:
        return "none"
    normalized = str(value or "none").strip().lower()
    return normalized if normalized in _CONFIDENCE_ORDER else "none"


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


def _candidate_count_score(
    candidates: list[dict[str, Any]], candidate_id: str
) -> tuple[int, float | None]:
    for candidate in candidates:
        if str(candidate.get("id") or "") != candidate_id:
            continue
        count = candidate.get("count")
        score = candidate.get("score")
        return (
            int(count) if isinstance(count, int) else 0,
            float(score) if isinstance(score, int | float) else None,
        )
    return 0, None


def _overall_confidence(account_confidence: str, category_confidence: str) -> str:
    account_rank = _CONFIDENCE_ORDER.get(account_confidence, 0)
    category_rank = _CONFIDENCE_ORDER.get(category_confidence, 0)
    if account_rank >= 2 and category_rank >= 2:
        return "medium"
    if account_rank > 0 or category_rank > 0:
        return "low"
    return "none"


def _deterministic_has_actionable_suggestion(fallback: dict[str, Any]) -> bool:
    """Return local suggestions immediately when the composer can display them."""
    fields = (
        (fallback.get("top_account"), fallback.get("top_account_confidence")),
        (fallback.get("top_category"), fallback.get("top_category_confidence")),
        (fallback.get("suggested_tags"), fallback.get("tag_confidence")),
        (fallback.get("suggested_title"), fallback.get("title_confidence")),
    )
    return any(
        bool(value) and _CONFIDENCE_ORDER.get(str(confidence), 0) >= 2
        for value, confidence in fields
    )


def _latency_bound_provider_options(provider: str) -> dict[str, Any]:
    """Use the fastest supported mode for optional suggestion enrichment."""
    if provider in {"glm", "qwen"}:
        return {"thinking": False}
    if provider == "deepseek":
        return {"thinking": True, "reasoning_effort": "low"}
    return {}


class TransactionDefaultsSuggestionService:
    """Rerank safe ledger defaults through the transaction_defaults model slot."""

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
        self._owns_llm = llm is None
        self._repository = repository or LedgerTransactionRepository()
        self._model_timeout_seconds = model_timeout_seconds

    async def _canonical_accounts(self, transaction_type: str) -> list[dict[str, Any]]:
        get_for_type = getattr(self._repository, "get_accounts_for_type", None)
        if callable(get_for_type):
            result = await get_for_type(transaction_type)
            rows = result.get("source_accounts", []) if isinstance(result, dict) else []
        else:
            rows = await self._repository.get_all_accounts()

        return [
            {
                "id": str(row.get("id")),
                "name": str(row.get("name") or ""),
                "type": str(row.get("type") or row.get("account_type") or ""),
                "currency": str(row.get("currency_code") or row.get("currency") or ""),
            }
            for row in rows
            if row.get("id") and row.get("name")
        ]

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
            and row.get("is_leaf") is True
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
        fallback: dict[str, Any],
    ) -> list[dict[str, str]]:
        system = (
            "You choose safe defaults for one manual bookkeeping transaction. "
            "Return one JSON object only. The transaction type is fixed. "
            "Choose account_id and category_id only from the supplied canonical lists, "
            "or null when uncertain. Choose at most one tag from allowed_tags. "
            "Also propose suggested_title: a short line-item title in the user's "
            "language "
            "(prefer 2-8 words). Preserve who/occasion context (e.g. 和朋友). "
            "Strip amounts, currencies, dates/times, account names, and filler verbs. "
            "If the input is already a clean title, return it unchanged. "
            "Do not invent IDs, tags, or explanations outside the JSON schema."
        )
        payload = {
            "transaction": {
                "description": query,
                "amount": str(amount) if amount is not None else None,
                "type": transaction_type,
            },
            "canonical_accounts": accounts,
            "canonical_leaf_categories": categories,
            "allowed_tags": tags,
            "history_evidence": {
                "top_accounts": fallback.get("top_accounts", []),
                "top_categories": fallback.get("top_categories", []),
                "suggested_tags": fallback.get("suggested_tags", []),
                "suggested_title": fallback.get("suggested_title"),
                "recent_matches": fallback.get("recent_matches", []),
            },
            "response_schema": {
                "account_id": "canonical account id or null",
                "category_id": "canonical leaf category id or null",
                "tags": ["zero or one allowed tag"],
                "suggested_title": "short line-item title or null",
                "account_confidence": "none | low | medium | high",
                "category_confidence": "none | low | medium | high",
                "tag_confidence": "none | low | medium | high",
                "title_confidence": "none | low | medium | high",
                "reason": "brief selection rationale",
            },
        }
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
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
        fallback_accounts = list(fallback.get("top_accounts") or [])
        fallback_categories = list(fallback.get("top_categories") or [])

        # The model may upgrade or replace a field, but a null/absent pick must not
        # erase deterministic ledger-history evidence: keep the fallback
        # suggestion (and its confidence) so account/category/tag pills still
        # surface alongside a title-only rerank.
        account = accounts_by_id.get(account_id)
        if account is not None:
            count, score = _candidate_count_score(fallback_accounts, account_id)
            top_account = {
                "id": account_id,
                "name": account["name"],
                "count": count,
                "score": score,
            }
            result["top_account"] = top_account
            result["top_accounts"] = [
                top_account,
                *[
                    item
                    for item in fallback_accounts
                    if str(item.get("id")) != account_id
                ][:2],
            ]
            account_confidence = _normalized_confidence(
                raw.get("account_confidence"), has_value=True
            )
        else:
            account_confidence = _retained_confidence(
                fallback.get("top_account_confidence"),
                has_value=bool(fallback.get("top_account")),
            )

        category = categories_by_id.get(category_id)
        if category is not None:
            count, score = _candidate_count_score(fallback_categories, category_id)
            top_category = {
                "id": category_id,
                "name": category["name"],
                "path": category["path"],
                "count": count,
                "score": score,
            }
            result["top_category"] = top_category
            result["top_categories"] = [
                top_category,
                *[
                    item
                    for item in fallback_categories
                    if str(item.get("id")) != category_id
                ][:2],
            ]
            category_confidence = _normalized_confidence(
                raw.get("category_confidence"), has_value=True
            )
        else:
            category_confidence = _retained_confidence(
                fallback.get("top_category_confidence"),
                has_value=bool(fallback.get("top_category")),
            )

        if tags:
            result["suggested_tags"] = tags
            tag_confidence = _normalized_confidence(
                raw.get("tag_confidence"), has_value=True
            )
        else:
            tag_confidence = _retained_confidence(
                fallback.get("tag_confidence"),
                has_value=bool(fallback.get("suggested_tags")),
            )

        result["top_account_confidence"] = account_confidence
        result["top_category_confidence"] = category_confidence
        result["tag_confidence"] = tag_confidence
        result["confidence"] = _overall_confidence(
            account_confidence, category_confidence
        )
        raw_title = raw.get("suggested_title")
        suggested_title = str(raw_title).strip()[:80] if raw_title is not None else ""
        query_signal = str(fallback.get("description_signal") or "").strip()
        if suggested_title and suggested_title.casefold() != query_signal.casefold():
            result["suggested_title"] = suggested_title
            result["title_confidence"] = _normalized_confidence(
                raw.get("title_confidence"), has_value=True
            )
        elif not result.get("suggested_title"):
            result["suggested_title"] = None
            result["title_confidence"] = "none"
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
    ) -> dict[str, Any]:
        normalized_type = (transaction_type or "").strip().lower()
        if normalized_type not in {"expense", "income", "transfer"}:
            raise ValueError("transaction_type must be expense, income, or transfer")

        fallback = validate_bookkeeping_defaults_result(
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
        if _deterministic_has_actionable_suggestion(fallback):
            logger.debug(
                "transaction_defaults_skip_llm",
                reason="deterministic_actionable",
                match_strategy=fallback.get("match_strategy"),
                confidence=fallback.get("confidence"),
            )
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

                with ai_usage_scope(scenario="transaction_suggestions"):
                    content = await llm.chat(
                        messages=self._prompt(
                            query=query,
                            amount=amount,
                            transaction_type=normalized_type,
                            accounts=accounts,
                            categories=categories,
                            tags=allowed_tags,
                            fallback=fallback,
                        ),
                        max_tokens=1024,
                        temperature=0.0,
                        json_mode=True,
                        model=binding.model,
                        provider_options=_latency_bound_provider_options(
                            binding.provider
                        ),
                    )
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
        except TimeoutError:
            logger.warning(
                "transaction_defaults_model_timeout",
                transaction_type=normalized_type,
                provider=binding.provider,
                model=binding.model,
                timeout_seconds=self._model_timeout_seconds,
            )
            return fallback
        except Exception as exc:
            logger.warning(
                "transaction_defaults_model_fallback",
                error=str(exc),
                transaction_type=normalized_type,
                provider=binding.provider,
                model=binding.model,
            )
            return fallback
        finally:
            if owns_llm:
                await llm.close()
