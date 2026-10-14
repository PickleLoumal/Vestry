"""Actor-scoped PostgreSQL search over ledger-owned entities."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from vestry.ledger.db import session_scope
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.market.tools import MarketDataProvider

_LEDGER_GLOBAL_SEARCH_SQL = text(
    r"""
    WITH needle AS (
        SELECT
            lower(btrim(:query)) AS query,
            CASE
                WHEN btrim(:query) = '' THEN NULL
                ELSE websearch_to_tsquery('simple', btrim(:query))
            END AS tsquery
    ),
    candidates AS (
        SELECT
            'goal'::text AS entity,
            goal.id::text AS id,
            definition.title AS title,
            definition.purpose AS subtitle,
            NULL::numeric AS amount,
            NULL::text AS currency,
            concat_ws(
                ' ',
                definition.title,
                definition.purpose
            ) AS searchable,
            goal.updated_at AS changed_at
        FROM goals AS goal
        JOIN goal_definition_revisions AS definition
          ON definition.id = goal.current_definition_revision_id
         AND definition.goal_id = goal.id
         AND definition.ledger_id = goal.ledger_id
        WHERE goal.ledger_id = :ledger_id

        UNION ALL

        SELECT
            'subscription',
            subscription.id::text,
            subscription.name,
            initcap(schedule.frequency),
            subscription.amount,
            subscription.currency,
            concat_ws(
                ' ',
                subscription.name,
                subscription.source_url,
                subscription.tags::text
            ),
            subscription.created_at
        FROM subscriptions AS subscription
        JOIN subscription_schedule_revisions AS schedule
         ON schedule.subscription_id = subscription.id
         AND schedule.effective_from <= CURRENT_DATE
         AND (
             schedule.effective_until IS NULL
             OR CURRENT_DATE < schedule.effective_until
         )
        WHERE subscription.ledger_id = :ledger_id
          AND NOT EXISTS (
              SELECT 1
              FROM subscription_pauses pause
              WHERE pause.subscription_id = subscription.id
                AND pause.paused_from <= CURRENT_DATE
                AND (pause.resumed_on IS NULL OR CURRENT_DATE < pause.resumed_on)
          )

        UNION ALL

        SELECT
            'account',
            account.id::text,
            account.name,
            NULL::text,
            NULL::numeric,
            NULL::text,
            concat_ws(
                ' ',
                account.name,
                account.notes,
                account.card_last4,
                account.currency,
                account.type
            ),
            account.created_at
        FROM accounts AS account
        WHERE account.ledger_id = :ledger_id
          AND account.archived_at IS NULL
          AND account.is_system IS FALSE

        UNION ALL

        SELECT
            'transaction',
            transaction.id::text,
            nullif(btrim(transaction.description), ''),
            transaction.date::text,
            transaction.amount,
            transaction.currency,
            concat_ws(
                ' ',
                transaction.description,
                transaction.tags::text,
                transaction.external_ref,
                account.name,
                category.name
            ),
            transaction.created_at
        FROM current_transactions AS transaction
        JOIN accounts AS account ON account.id = transaction.account_id
        LEFT JOIN categories AS category ON category.id = transaction.category_id
        WHERE transaction.ledger_id = :ledger_id

        UNION ALL

        SELECT
            'installment',
            installment.id::text,
            installment.name,
            NULL::text,
            NULL::numeric,
            NULL::text,
            concat_ws(
                ' ',
                installment.name,
                installment.notes,
                installment.tags::text,
                installment.status
            ),
            installment.created_at
        FROM installments AS installment
        WHERE installment.ledger_id = :ledger_id
    ),
    scored AS (
        SELECT
            candidates.entity,
            candidates.id,
            coalesce(candidates.title, 'Untitled') AS title,
            candidates.subtitle,
            candidates.amount,
            candidates.currency,
            candidates.changed_at,
            CASE
                WHEN needle.query = '' THEN 0::real
                ELSE greatest(
                    ts_rank_cd(
                        to_tsvector('simple', lower(candidates.searchable)),
                        needle.tsquery
                    ),
                    word_similarity(needle.query, lower(candidates.searchable)),
                    similarity(needle.query, lower(candidates.title))
                )
            END AS rank
        FROM candidates
        CROSS JOIN needle
        WHERE
            needle.query = ''
            OR to_tsvector('simple', lower(candidates.searchable)) @@ needle.tsquery
            OR lower(candidates.searchable) LIKE
                '%' || replace(
                    replace(replace(needle.query, '\', '\\'), '%', '\%'),
                    '_',
                    '\_'
                ) || '%' ESCAPE '\'
            OR (
                char_length(needle.query) >= 3
                AND (
                    lower(candidates.title) % needle.query
                    OR needle.query <% lower(candidates.searchable)
                )
            )
    ),
    ranked AS (
        SELECT
            scored.*,
            row_number() OVER (
                PARTITION BY scored.entity
                ORDER BY scored.rank DESC, scored.changed_at DESC, scored.id
            ) AS entity_rank
        FROM scored
    )
    SELECT entity, id, title, subtitle, amount, currency, changed_at, rank
    FROM ranked
    WHERE entity_rank <= :limit_per_entity
    ORDER BY rank DESC, changed_at DESC, id
    """
)


class LedgerGlobalSearchRepository(LedgerRepositoryBase):
    """Search the five ledger-backed global-search entity types in one query."""

    def __init__(
        self,
        ledger_id: str | None = None,
        *,
        market_data_provider: MarketDataProvider,
        owner_user_id: str | None = None,
    ) -> None:
        super().__init__(ledger_id=ledger_id, owner_user_id=owner_user_id)
        self._market_data_provider = market_data_provider

    async def search(
        self,
        query: str,
        *,
        limit_per_entity: int,
    ) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            result = await session.execute(
                _LEDGER_GLOBAL_SEARCH_SQL,
                {
                    "query": query,
                    "ledger_id": ledger_id,
                    "limit_per_entity": limit_per_entity,
                },
            )
            rows = list(result.mappings())

        account_ids = {
            str(row["id"]) for row in rows if str(row["entity"]) == "account"
        }
        account_balances: dict[str, tuple[float | None, str | None]] = {}
        if account_ids:
            accounts = await LedgerAccountRepository(
                ledger_id=str(ledger_id),
                market_data_provider=self._market_data_provider,
                owner_user_id=self._owner_user_id,
            ).get_account_balances(sorted(account_ids))
            account_balances = {
                str(account["id"]): (
                    float(account["current_balance"]),
                    str(account["currency_code"]),
                )
                for account in accounts
                if str(account["id"]) in account_ids
            }

        installment_ids = {
            str(row["id"]) for row in rows if str(row["entity"]) == "installment"
        }
        installment_progress: dict[str, dict[str, Any]] = {}
        if installment_ids:
            installments = await LedgerInstallmentRepository(
                ledger_id=str(ledger_id),
                market_data_provider=self._market_data_provider,
                owner_user_id=self._owner_user_id,
            ).list()
            installment_progress = {
                str(installment["id"]): {
                    "installments_paid": int(installment["installments_paid"]),
                    "installments_total": int(installment["installments_total"]),
                    "paid_amount": float(installment["paid_amount"]),
                    "remaining_amount": float(installment["remaining_amount"]),
                    "currency": str(installment["currency"]),
                }
                for installment in installments
                if str(installment["id"]) in installment_ids
            }

        items: list[dict[str, Any]] = []
        for row in rows:
            entity = str(row["entity"])
            item_id = str(row["id"])
            amount = float(row["amount"]) if row["amount"] is not None else None
            currency = str(row["currency"]) if row["currency"] is not None else None
            if entity == "account":
                amount, currency = account_balances.get(item_id, (None, None))
            items.append(
                {
                    "entity": entity,
                    "id": item_id,
                    "title": str(row["title"]),
                    "subtitle": str(row["subtitle"] or "") or None,
                    "amount": amount,
                    "currency": currency,
                    "installment_progress": installment_progress.get(item_id)
                    if entity == "installment"
                    else None,
                    "updated_at": row["changed_at"],
                    "score": float(row["rank"] or 0),
                }
            )
        return items
