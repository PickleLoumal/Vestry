"""Make Journal revisions and Postings the only transaction truth.

Revision ID: 20260807_0085
Revises: 20260807_0084
Create Date: 2026-08-07

This is an intentional hard cut. Operators must quiesce every Ledger writer
before running the migration and deploy the new backend only after it commits.
The migration also takes explicit PostgreSQL table locks: a writer that was not
quiesced cannot cross the semantic snapshot/cutover boundary.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260807_0085"
down_revision: str | None = "20260807_0084"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_UUID_PATTERN = (
    "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-"
    "[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    "[0-9a-fA-F]{12}$"
)


def _split_sql_statements(sql: str) -> tuple[str, ...]:
    """Split PostgreSQL batches without breaking quoted or dollar bodies."""

    statements: list[str] = []
    start = 0
    index = 0
    single_quoted = False
    double_quoted = False
    line_comment = False
    block_comment_depth = 0
    dollar_tag: str | None = None
    while index < len(sql):
        if line_comment:
            if sql[index] == "\n":
                line_comment = False
            index += 1
            continue
        if block_comment_depth:
            if sql.startswith("/*", index):
                block_comment_depth += 1
                index += 2
            elif sql.startswith("*/", index):
                block_comment_depth -= 1
                index += 2
            else:
                index += 1
            continue
        if dollar_tag is not None:
            if sql.startswith(dollar_tag, index):
                index += len(dollar_tag)
                dollar_tag = None
            else:
                index += 1
            continue
        if single_quoted:
            if sql[index] == "'":
                if index + 1 < len(sql) and sql[index + 1] == "'":
                    index += 2
                else:
                    single_quoted = False
                    index += 1
            else:
                index += 1
            continue
        if double_quoted:
            if sql[index] == '"':
                if index + 1 < len(sql) and sql[index + 1] == '"':
                    index += 2
                else:
                    double_quoted = False
                    index += 1
            else:
                index += 1
            continue

        if sql.startswith("--", index):
            line_comment = True
            index += 2
            continue
        if sql.startswith("/*", index):
            block_comment_depth = 1
            index += 2
            continue
        if sql[index] == "'":
            single_quoted = True
            index += 1
            continue
        if sql[index] == '"':
            double_quoted = True
            index += 1
            continue
        if sql[index] == "$":
            tag_end = sql.find("$", index + 1)
            if tag_end != -1:
                tag_body = sql[index + 1 : tag_end]
                valid_tag = not tag_body or (
                    (tag_body[0].isalpha() or tag_body[0] == "_")
                    and all(char.isalnum() or char == "_" for char in tag_body)
                )
                if valid_tag:
                    dollar_tag = sql[index : tag_end + 1]
                    index = tag_end + 1
                    continue
        if sql[index] == ";":
            statement = sql[start:index].strip()
            if statement:
                statements.append(statement)
            start = index + 1
        index += 1

    if single_quoted or double_quoted or block_comment_depth or dollar_tag is not None:
        raise ValueError("unterminated quoted SQL in canonical transaction migration")
    trailing = sql[start:].strip()
    if trailing:
        statements.append(trailing)
    return tuple(statements)


def _execute_sql_batch(sql: str) -> None:
    """Execute one PostgreSQL top-level statement per asyncpg prepare call."""

    for statement in _split_sql_statements(sql):
        op.execute(statement)


def _lock_and_fail_closed_preflight() -> None:
    """Freeze writers and reject every topology that requires inference."""

    _execute_sql_batch(
        f"""
        SET LOCAL lock_timeout = '30s';
        SET LOCAL statement_timeout = '15min';
        -- Persisted API snapshots use Python datetime.isoformat() semantics.
        -- Keep PostgreSQL's jsonb timestamp rendering topology-independent.
        SET LOCAL TIME ZONE 'UTC';
        SELECT pg_advisory_xact_lock(
            hashtext('vestry:canonical-transaction-v1')
        );

        LOCK TABLE
            ledgers,
            accounts,
            categories,
            transactions,
            journal_entries,
            postings,
            fx_execution_contexts,
            automation_event_outbox,
            proposal_groups,
            proposal_items,
            proposal_revisions
        IN ACCESS EXCLUSIVE MODE;

        DO $$
        BEGIN
            IF (to_regclass('memory.automations') IS NULL)
               <> (to_regclass('memory.automation_runs') IS NULL) THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: partial Automation schema detected';
            END IF;
            IF to_regclass('memory.automations') IS NOT NULL THEN
                EXECUTE
                    'LOCK TABLE memory.automations, memory.automation_runs '
                    'IN ACCESS EXCLUSIVE MODE';
            END IF;
            IF to_regclass('memory.rag_conversations') IS NOT NULL THEN
                EXECUTE
                    'LOCK TABLE memory.rag_conversations '
                    'IN ACCESS EXCLUSIVE MODE';
            END IF;
            IF to_regclass('memory.rag_memory_short') IS NOT NULL THEN
                EXECUTE
                    'LOCK TABLE memory.rag_memory_short '
                    'IN ACCESS EXCLUSIVE MODE';
            END IF;
            IF to_regclass('proposal_legacy_records') IS NOT NULL THEN
                EXECUTE
                    'LOCK TABLE proposal_legacy_records '
                    'IN ACCESS EXCLUSIVE MODE';
            END IF;
        END
        $$;

        DO $$
        DECLARE
            invalid_count bigint;
        BEGIN
            SELECT count(*) INTO invalid_count
            FROM (
                SELECT owner_user_id
                FROM ledgers
                GROUP BY owner_user_id
                HAVING count(*) > 1
            ) AS duplicate_owner;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % owners have multiple ledgers; repair explicitly without merging currencies or financial data',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM proposal_groups AS pending_owner
            WHERE pending_owner.status = 'pending'
              AND (
                  SELECT count(*)
                  FROM ledgers
                  WHERE owner_user_id = pending_owner.actor
              ) <> 1;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % owners with pending proposal groups lack one exact canonical ledger',
                    invalid_count;
            END IF;

            IF to_regclass('proposal_legacy_records') IS NOT NULL THEN
                EXECUTE $query$
                    SELECT count(*)
                    FROM proposal_legacy_records AS pending_owner
                    WHERE pending_owner.status = 'pending'
                      AND (
                          SELECT count(*)
                          FROM ledgers
                          WHERE owner_user_id = pending_owner.actor
                      ) <> 1
                $query$ INTO invalid_count;
            ELSE
                invalid_count := 0;
            END IF;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % owners with pending legacy proposals lack one exact canonical ledger',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM (
                SELECT reporting_currency AS currency
                FROM ledgers
                UNION ALL
                SELECT currency FROM accounts
                UNION ALL
                SELECT currency FROM transactions
                UNION ALL
                SELECT currency FROM postings
                UNION ALL
                SELECT original_currency FROM fx_execution_contexts
                UNION ALL
                SELECT settled_currency FROM fx_execution_contexts
                UNION ALL
                SELECT fee_currency FROM fx_execution_contexts
                WHERE fee_currency IS NOT NULL
                UNION ALL
                SELECT gain_loss_currency FROM fx_execution_contexts
                WHERE gain_loss_currency IS NOT NULL
            ) AS financial_currency
            WHERE financial_currency.currency !~ '^[A-Z]{{3}}$';
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % financial rows use a non-canonical ISO currency code',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM categories AS child
            LEFT JOIN categories AS parent
              ON parent.id = child.parent_id
            WHERE child.parent_id IS NOT NULL
              AND (
                  parent.id IS NULL
                  OR parent.ledger_id <> child.ledger_id
                  OR parent.type <> child.type
              );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % category parent links cross ledger or category type',
                    invalid_count;
            END IF;

            -- Journal-less same-currency rows have one deterministic conversion.
            -- Ambiguous account, currency, type, or FX rows are remediated before
            -- the cut rather than guessed inside it.
            SELECT count(*) INTO invalid_count
            FROM transactions AS transaction
            LEFT JOIN accounts AS source_account
              ON source_account.id = transaction.account_id
             AND source_account.ledger_id = transaction.ledger_id
            LEFT JOIN accounts AS destination_account
              ON destination_account.id = transaction.counter_account_id
             AND destination_account.ledger_id = transaction.ledger_id
            WHERE transaction.journal_entry_id IS NULL
              AND NOT (
                  transaction.amount > 0
                  AND source_account.id IS NOT NULL
                  AND transaction.currency = source_account.currency
                  AND (
                      (
                          transaction.type IN ('expense', 'income')
                          AND transaction.counter_account_id IS NULL
                      )
                      OR (
                          transaction.type = 'transfer'
                          AND destination_account.id IS NOT NULL
                          AND destination_account.id <> source_account.id
                          AND destination_account.currency = transaction.currency
                      )
                  )
              );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % journal-less rows require ambiguous account, currency, type, or FX inference',
                    invalid_count;
            END IF;

            -- Every extant projection is the pointer to one terminal posted
            -- revision. A non-terminal pointer would make chain ownership
            -- ambiguous even if its status happened to be posted.
            SELECT count(*) INTO invalid_count
            FROM transactions AS transaction
            LEFT JOIN journal_entries AS journal
              ON journal.id = transaction.journal_entry_id
            WHERE transaction.journal_entry_id IS NOT NULL
              AND (
                  journal.id IS NULL
                  OR journal.ledger_id <> transaction.ledger_id
                  OR journal.status <> 'posted'
                  OR EXISTS (
                      SELECT 1
                      FROM journal_entries AS successor
                      WHERE successor.supersedes_journal_entry_id = journal.id
                  )
              );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % roots point to missing, cross-ledger, non-posted, or non-terminal Journals',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM journal_entries
            WHERE NOT (
                (
                    status = 'posted'
                    AND status_changed_at IS NULL
                    AND status_change_reason IS NULL
                )
                OR (
                    status IN ('superseded', 'voided')
                    AND status_changed_at IS NOT NULL
                    AND COALESCE(btrim(status_change_reason), '') <> ''
                )
            );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % Journal revisions lack exact lifecycle audit metadata',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM (
                SELECT supersedes_journal_entry_id
                FROM journal_entries
                WHERE supersedes_journal_entry_id IS NOT NULL
                GROUP BY supersedes_journal_entry_id
                HAVING count(*) > 1
            ) AS branch;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % Journal revision branches exist',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM journal_entries AS successor
            JOIN journal_entries AS predecessor
              ON predecessor.id = successor.supersedes_journal_entry_id
            WHERE successor.ledger_id <> predecessor.ledger_id;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % revision links cross ledgers',
                    invalid_count;
            END IF;

            WITH RECURSIVE walk AS (
                SELECT journal.id AS start_id,
                       journal.id AS current_id,
                       journal.supersedes_journal_entry_id AS next_id,
                       ARRAY[journal.id]::uuid[] AS path,
                       false AS cycle
                FROM journal_entries AS journal
                UNION ALL
                SELECT walk.start_id,
                       predecessor.id,
                       predecessor.supersedes_journal_entry_id,
                       walk.path || predecessor.id,
                       predecessor.id = ANY(walk.path)
                FROM walk
                JOIN journal_entries AS predecessor
                  ON predecessor.id = walk.next_id
                WHERE walk.next_id IS NOT NULL
                  AND NOT walk.cycle
            )
            SELECT count(DISTINCT start_id) INTO invalid_count
            FROM walk
            WHERE cycle;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % cyclic Journal lineages exist',
                    invalid_count;
            END IF;

            -- The manual provider never owns an alternate source identity.
            -- A historical custom source_id under provider=transaction cannot
            -- be silently rewritten to the aggregate UUID.
            SELECT count(*) INTO invalid_count
            FROM transactions AS transaction
            LEFT JOIN journal_entries AS journal
              ON journal.id = transaction.journal_entry_id
            WHERE lower(btrim(COALESCE(
                      NULLIF(btrim(journal.source_type), ''),
                      NULLIF(btrim(transaction.source_type), ''),
                      'transaction'
                  ))) = 'transaction'
              AND COALESCE(
                      NULLIF(btrim(journal.source_id), ''),
                      NULLIF(btrim(transaction.source_id), '')
                  ) IS NOT NULL
              AND COALESCE(
                      NULLIF(btrim(journal.source_id), ''),
                      NULLIF(btrim(transaction.source_id), '')
                  ) <> transaction.id::text;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % manual roots carry a conflicting source identity',
                    invalid_count;
            END IF;

            -- Provider identity is normalized once. When both historical
            -- projections carry a value they must already describe the same
            -- provider/entity; choosing one would manufacture provenance.
            SELECT count(*) INTO invalid_count
            FROM transactions AS transaction
            JOIN journal_entries AS journal
              ON journal.id = transaction.journal_entry_id
            WHERE lower(btrim(COALESCE(
                      NULLIF(btrim(journal.source_type), ''),
                      NULLIF(btrim(transaction.source_type), ''),
                      'transaction'
                  ))) = ''
               OR (
                   NULLIF(btrim(journal.source_type), '') IS NOT NULL
                   AND NULLIF(btrim(transaction.source_type), '') IS NOT NULL
                   AND lower(btrim(journal.source_type))
                       <> lower(btrim(transaction.source_type))
               )
               OR (
                   NULLIF(btrim(journal.source_id), '') IS NOT NULL
                   AND NULLIF(btrim(transaction.source_id), '') IS NOT NULL
                   AND btrim(journal.source_id) <> btrim(transaction.source_id)
               );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % roots have conflicting provider or entity identity projections',
                    invalid_count;
            END IF;

            -- Old user deletion removed the projection but deliberately retained
            -- a voided Journal. Such a root is recoverable only when the whole
            -- chain proves the old transaction UUID and the durable delete event
            -- proves its classification metadata.
            WITH terminal_orphan AS (
                SELECT journal.*,
                       CASE
                           WHEN COALESCE(btrim(journal.source_id), '')
                               ~* '{_UUID_PATTERN}'
                           THEN btrim(journal.source_id)::uuid
                       END AS transaction_id
                FROM journal_entries AS journal
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM journal_entries AS successor
                    WHERE successor.supersedes_journal_entry_id = journal.id
                )
                  AND NOT EXISTS (
                    SELECT 1
                    FROM transactions AS transaction
                    WHERE transaction.journal_entry_id = journal.id
                )
            )
            SELECT count(*) INTO invalid_count
            FROM terminal_orphan
            WHERE status <> 'voided'
               OR lower(btrim(COALESCE(source_type, ''))) <> 'transaction'
               OR COALESCE(btrim(source_id), '') !~* '{_UUID_PATTERN}';
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % orphan Journal roots lack a provable voided transaction UUID',
                    invalid_count;
            END IF;

            WITH terminal_orphan AS (
                SELECT journal.*,
                       CASE
                           WHEN COALESCE(btrim(journal.source_id), '')
                               ~* '{_UUID_PATTERN}'
                           THEN btrim(journal.source_id)::uuid
                       END AS transaction_id
                FROM journal_entries AS journal
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM journal_entries AS successor
                    WHERE successor.supersedes_journal_entry_id = journal.id
                )
                  AND NOT EXISTS (
                    SELECT 1
                    FROM transactions AS transaction
                    WHERE transaction.journal_entry_id = journal.id
                )
            )
            SELECT count(*) INTO invalid_count
            FROM terminal_orphan AS leaf
            WHERE EXISTS (
                    SELECT 1
                    FROM transactions AS transaction
                    WHERE transaction.id = leaf.transaction_id
                )
               OR NOT EXISTS (
                    SELECT 1
                    FROM automation_event_outbox AS event
                    WHERE event.ledger_id = leaf.ledger_id
                      AND event.event_type = 'ledger.transaction.deleted'
                      AND event.source_ref =
                          'transaction:' || leaf.transaction_id::text
                      AND event.payload->>'id' = leaf.transaction_id::text
                      AND event.payload->>'journal_entry_id' = leaf.id::text
                      AND jsonb_typeof(event.payload->'tags') = 'array'
                      AND jsonb_typeof(
                          event.payload->'exclude_from_budget'
                      ) = 'boolean'
                      AND jsonb_typeof(
                          event.payload->'exclude_from_ei'
                      ) = 'boolean'
                );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % orphan UUIDs conflict or lack durable delete evidence',
                    invalid_count;
            END IF;

            WITH RECURSIVE terminal_orphan AS (
                SELECT journal.id AS leaf_id,
                       journal.supersedes_journal_entry_id,
                       CASE
                           WHEN COALESCE(btrim(journal.source_id), '')
                               ~* '{_UUID_PATTERN}'
                           THEN btrim(journal.source_id)::uuid
                       END AS transaction_id
                FROM journal_entries AS journal
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM journal_entries AS successor
                    WHERE successor.supersedes_journal_entry_id = journal.id
                )
                  AND NOT EXISTS (
                    SELECT 1
                    FROM transactions AS transaction
                    WHERE transaction.journal_entry_id = journal.id
                )
            ), orphan_lineage AS (
                SELECT leaf_id,
                       leaf_id AS journal_id,
                       supersedes_journal_entry_id,
                       transaction_id
                FROM terminal_orphan
                UNION ALL
                SELECT lineage.leaf_id,
                       predecessor.id,
                       predecessor.supersedes_journal_entry_id,
                       lineage.transaction_id
                FROM orphan_lineage AS lineage
                JOIN journal_entries AS predecessor
                  ON predecessor.id = lineage.supersedes_journal_entry_id
            )
            SELECT count(*) INTO invalid_count
            FROM orphan_lineage AS lineage
            JOIN journal_entries AS journal
              ON journal.id = lineage.journal_id
            WHERE lower(btrim(COALESCE(journal.source_type, '')))
                      <> 'transaction'
               OR COALESCE(btrim(journal.source_id), '')
                      !~* '{_UUID_PATTERN}'
               OR CASE
                      WHEN COALESCE(btrim(journal.source_id), '')
                          ~* '{_UUID_PATTERN}'
                      THEN btrim(journal.source_id)::uuid
                  END <> lineage.transaction_id;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % orphan lineage rows disagree on their stable transaction UUID',
                    invalid_count;
            END IF;

            WITH terminal_orphan AS (
                SELECT CASE
                           WHEN COALESCE(btrim(journal.source_id), '')
                               ~* '{_UUID_PATTERN}'
                           THEN btrim(journal.source_id)::uuid
                       END AS transaction_id
                FROM journal_entries AS journal
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM journal_entries AS successor
                    WHERE successor.supersedes_journal_entry_id = journal.id
                )
                  AND NOT EXISTS (
                    SELECT 1
                    FROM transactions AS transaction
                    WHERE transaction.journal_entry_id = journal.id
                )
            )
            SELECT count(*) INTO invalid_count
            FROM (
                SELECT transaction_id
                FROM terminal_orphan
                GROUP BY transaction_id
                HAVING count(*) > 1
            ) AS duplicate;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % orphan chains claim the same stable transaction UUID',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM categories AS category
            WHERE EXISTS (
                SELECT 1
                FROM transactions AS transaction
                WHERE transaction.category_id = category.id
            )
              AND EXISTS (
                SELECT 1
                FROM categories AS child
                WHERE child.parent_id = category.id
            );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % parent categories are assigned to transactions; map them to leaves first',
                    invalid_count;
            END IF;
        END
        $$;
        """
    )


def _migrate_automation_capability_snapshots() -> None:
    """Hard-cut persisted Automation snapshots to the canonical read tool."""

    _execute_sql_batch(
        """
        CREATE OR REPLACE FUNCTION pg_temp.vestry_canonical_tool_config(
            config jsonb
        ) RETURNS jsonb
        LANGUAGE SQL
        IMMUTABLE
        STRICT
        AS $$
            SELECT CASE
                WHEN NOT (config ? 'enabled_tool_names') THEN config
                ELSE jsonb_set(
                    config,
                    '{enabled_tool_names}',
                    (
                        SELECT COALESCE(
                            jsonb_agg(to_jsonb(name) ORDER BY first_position),
                            '[]'::jsonb
                        )
                        FROM (
                            SELECT CASE
                                       WHEN raw_name =
                                           'ledger_recent_spending_read'
                                       THEN 'ledger_transactions_query'
                                       ELSE raw_name
                                   END AS name,
                                   min(position) AS first_position
                            FROM jsonb_array_elements_text(
                                config->'enabled_tool_names'
                            ) WITH ORDINALITY AS item(raw_name, position)
                            GROUP BY CASE
                                WHEN raw_name = 'ledger_recent_spending_read'
                                THEN 'ledger_transactions_query'
                                ELSE raw_name
                            END
                        ) AS canonical
                    ),
                    true
                )
            END
        $$;

        CREATE OR REPLACE FUNCTION pg_temp.vestry_canonical_tool_grants(
            grants jsonb
        ) RETURNS jsonb
        LANGUAGE SQL
        IMMUTABLE
        STRICT
        AS $$
            WITH mapped AS (
                SELECT CASE
                           WHEN grant_record->>'tool_name' =
                               'ledger_recent_spending_read'
                           THEN jsonb_set(
                               grant_record,
                               '{tool_name}',
                               '"ledger_transactions_query"'::jsonb,
                               false
                           )
                           ELSE grant_record
                       END AS grant_record,
                       position
                FROM jsonb_array_elements(grants)
                     WITH ORDINALITY AS item(grant_record, position)
            ), deduplicated AS (
                SELECT grant_record, min(position) AS first_position
                FROM mapped
                GROUP BY grant_record
            )
            SELECT COALESCE(
                jsonb_agg(grant_record ORDER BY first_position),
                '[]'::jsonb
            )
            FROM deduplicated
        $$;

        DO $$
        DECLARE
            invalid_count bigint;
        BEGIN
            IF to_regclass('memory.automations') IS NULL THEN
                RETURN;
            END IF;

            -- A running attempt may already have admitted the old capability
            -- into an in-memory tool pool. Quiescence is therefore a data
            -- precondition, not just an operator promise.
            SELECT count(*) INTO invalid_count
            FROM memory.automation_runs AS run
            WHERE run.status IN ('running', 'needs_approval')
              AND (
                  strpos(
                      run.instruction_snapshot,
                      'ledger_recent_spending_read'
                  ) > 0
                  OR strpos(
                      run.config_snapshot::text,
                      'ledger_recent_spending_read'
                  ) > 0
                  OR strpos(
                      run.grants_snapshot::text,
                      'ledger_recent_spending_read'
                  ) > 0
              );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % in-flight Automation runs still carry ledger_recent_spending_read',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM (
                SELECT id, execution_config AS config
                FROM memory.automations
                WHERE strpos(
                    execution_config::text,
                    'ledger_recent_spending_read'
                ) > 0
                UNION ALL
                SELECT id, config_snapshot
                FROM memory.automation_runs
                WHERE strpos(
                    config_snapshot::text,
                    'ledger_recent_spending_read'
                ) > 0
            ) AS persisted
            WHERE CASE
                WHEN jsonb_typeof(
                    persisted.config->'enabled_tool_names'
                ) IS DISTINCT FROM 'array' THEN true
                ELSE EXISTS (
                    SELECT 1
                    FROM jsonb_array_elements(
                        persisted.config->'enabled_tool_names'
                    ) AS item(value)
                    WHERE jsonb_typeof(item.value) <> 'string'
                ) OR strpos(
                    pg_temp.vestry_canonical_tool_config(
                        persisted.config
                    )::text,
                    'ledger_recent_spending_read'
                ) > 0
            END;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % Automation configs contain an unprovable legacy tool reference',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM (
                SELECT id, grants
                FROM memory.automations
                WHERE strpos(
                    grants::text,
                    'ledger_recent_spending_read'
                ) > 0
                UNION ALL
                SELECT id, grants_snapshot
                FROM memory.automation_runs
                WHERE strpos(
                    grants_snapshot::text,
                    'ledger_recent_spending_read'
                ) > 0
            ) AS persisted
            WHERE CASE
                WHEN jsonb_typeof(persisted.grants) <> 'array' THEN true
                ELSE EXISTS (
                    SELECT 1
                    FROM jsonb_array_elements(persisted.grants) AS item(value)
                    WHERE jsonb_typeof(item.value) <> 'object'
                ) OR strpos(
                    pg_temp.vestry_canonical_tool_grants(
                        persisted.grants
                    )::text,
                    'ledger_recent_spending_read'
                ) > 0
            END;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % Automation grants contain an unprovable legacy tool reference',
                    invalid_count;
            END IF;

            WITH owners AS (
                SELECT 'definition'::text AS owner_type, id, grants
                FROM memory.automations
                WHERE EXISTS (
                    SELECT 1
                    FROM jsonb_array_elements(grants) AS item(value)
                    WHERE item.value->>'tool_name' =
                        'ledger_recent_spending_read'
                )
                UNION ALL
                SELECT 'run', id, grants_snapshot
                FROM memory.automation_runs
                WHERE EXISTS (
                    SELECT 1
                    FROM jsonb_array_elements(grants_snapshot) AS item(value)
                    WHERE item.value->>'tool_name' =
                        'ledger_recent_spending_read'
                )
            ), mapped AS (
                SELECT owner.owner_type,
                       owner.id,
                       CASE
                           WHEN item.value->>'tool_name' =
                               'ledger_recent_spending_read'
                           THEN jsonb_set(
                               item.value,
                               '{tool_name}',
                               '"ledger_transactions_query"'::jsonb,
                               false
                           )
                           ELSE item.value
                       END AS grant_record
                FROM owners AS owner
                CROSS JOIN LATERAL jsonb_array_elements(
                    owner.grants
                ) AS item(value)
                WHERE item.value->>'tool_name' IN (
                    'ledger_recent_spending_read',
                    'ledger_transactions_query'
                )
            )
            SELECT count(*) INTO invalid_count
            FROM (
                SELECT owner_type, id
                FROM mapped
                GROUP BY owner_type, id
                HAVING count(DISTINCT grant_record) > 1
            ) AS conflict;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % Automation snapshots have conflicting legacy/canonical grants',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM (
                SELECT id, instruction
                FROM memory.automations
                WHERE strpos(
                    instruction,
                    'ledger_recent_spending_read'
                ) > 0
                UNION ALL
                SELECT id, instruction_snapshot
                FROM memory.automation_runs
                WHERE strpos(
                    instruction_snapshot,
                    'ledger_recent_spending_read'
                ) > 0
            ) AS persisted
            WHERE strpos(
                      regexp_replace(
                          persisted.instruction,
                          '\\mledger_recent_spending_read\\M',
                          'ledger_transactions_query',
                          'g'
                      ),
                      'ledger_recent_spending_read'
                  ) > 0
               OR persisted.instruction ~
                      '\\mledger_transactions_query\\M';
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % Automation instructions contain ambiguous legacy/canonical tool prose',
                    invalid_count;
            END IF;

            UPDATE memory.automations
            SET execution_config = CASE
                    WHEN strpos(
                        execution_config::text,
                        'ledger_recent_spending_read'
                    ) > 0
                    THEN pg_temp.vestry_canonical_tool_config(execution_config)
                    ELSE execution_config
                END,
                grants = CASE
                    WHEN strpos(
                        grants::text,
                        'ledger_recent_spending_read'
                    ) > 0
                    THEN pg_temp.vestry_canonical_tool_grants(grants)
                    ELSE grants
                END,
                instruction = CASE
                    WHEN strpos(
                        instruction,
                        'ledger_recent_spending_read'
                    ) > 0
                    THEN regexp_replace(
                        instruction,
                        '\\mledger_recent_spending_read\\M',
                        'ledger_transactions_query',
                        'g'
                    )
                    ELSE instruction
                END,
                version = version + 1,
                updated_at = now()
            WHERE strpos(
                    instruction,
                    'ledger_recent_spending_read'
                  ) > 0
               OR strpos(
                    execution_config::text,
                    'ledger_recent_spending_read'
                  ) > 0
               OR strpos(
                    grants::text,
                    'ledger_recent_spending_read'
                  ) > 0;

            UPDATE memory.automation_runs
            SET config_snapshot = CASE
                    WHEN strpos(
                        config_snapshot::text,
                        'ledger_recent_spending_read'
                    ) > 0
                    THEN pg_temp.vestry_canonical_tool_config(config_snapshot)
                    ELSE config_snapshot
                END,
                grants_snapshot = CASE
                    WHEN strpos(
                        grants_snapshot::text,
                        'ledger_recent_spending_read'
                    ) > 0
                    THEN pg_temp.vestry_canonical_tool_grants(grants_snapshot)
                    ELSE grants_snapshot
                END,
                instruction_snapshot = CASE
                    WHEN strpos(
                        instruction_snapshot,
                        'ledger_recent_spending_read'
                    ) > 0
                    THEN regexp_replace(
                        instruction_snapshot,
                        '\\mledger_recent_spending_read\\M',
                        'ledger_transactions_query',
                        'g'
                    )
                    ELSE instruction_snapshot
                END,
                updated_at = now()
            WHERE strpos(
                    instruction_snapshot,
                    'ledger_recent_spending_read'
                  ) > 0
               OR strpos(
                    config_snapshot::text,
                    'ledger_recent_spending_read'
                  ) > 0
               OR strpos(
                    grants_snapshot::text,
                    'ledger_recent_spending_read'
                  ) > 0;

            SELECT count(*) INTO invalid_count
            FROM (
                SELECT instruction AS instruction_text,
                       execution_config AS config,
                       grants
                FROM memory.automations
                UNION ALL
                SELECT instruction_snapshot,
                       config_snapshot,
                       grants_snapshot
                FROM memory.automation_runs
            ) AS persisted
            WHERE strpos(
                      persisted.instruction_text,
                      'ledger_recent_spending_read'
                  ) > 0
               OR strpos(
                      persisted.config::text,
                      'ledger_recent_spending_read'
                  ) > 0
               OR strpos(
                      persisted.grants::text,
                      'ledger_recent_spending_read'
                  ) > 0;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: % persisted Automation snapshots retain ledger_recent_spending_read',
                    invalid_count;
            END IF;
        END
        $$;
        """
    )


def _hard_cut_legacy_proposals_and_approval_snapshots() -> None:
    """Move legacy proposal state to groups, then remove every alias store."""

    _execute_sql_batch(
        """
        CREATE TEMP TABLE vestry_legacy_proposal_map (
            proposal_id varchar(80) PRIMARY KEY,
            group_id varchar(80) NOT NULL,
            item_id varchar(80) NOT NULL,
            session_id varchar(128) NOT NULL,
            actor varchar(256) NOT NULL
        ) ON COMMIT DROP;

        DO $$
        DECLARE
            invalid_count bigint;
            legacy_table_exists boolean :=
                to_regclass('proposal_legacy_records') IS NOT NULL;
            legacy_column_exists boolean;
        BEGIN
            IF to_regclass('proposal_groups') IS NULL
               OR to_regclass('proposal_items') IS NULL
               OR to_regclass('proposal_revisions') IS NULL THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: normalized proposal tables are incomplete';
            END IF;

            SELECT EXISTS (
                SELECT 1
                FROM pg_attribute
                WHERE attrelid = 'proposal_items'::regclass
                  AND attname = 'legacy_proposal_id'
                  AND NOT attisdropped
            ) INTO legacy_column_exists;

            IF legacy_column_exists THEN
                SELECT count(*) INTO invalid_count
                FROM proposal_items
                WHERE legacy_proposal_id IS NOT NULL
                  AND (
                      legacy_proposal_id = ''
                      OR legacy_proposal_id <> btrim(legacy_proposal_id)
                  );
                IF invalid_count > 0 THEN
                    RAISE EXCEPTION
                        'canonical proposal cut refused: % malformed item aliases',
                        invalid_count;
                END IF;

                INSERT INTO vestry_legacy_proposal_map (
                    proposal_id, group_id, item_id, session_id, actor
                )
                SELECT item.legacy_proposal_id,
                       item.group_id,
                       item.item_id,
                       proposal_group.session_id,
                       proposal_group.actor
                FROM proposal_items AS item
                JOIN proposal_groups AS proposal_group
                  ON proposal_group.group_id = item.group_id
                WHERE item.legacy_proposal_id IS NOT NULL;
            END IF;

            IF NOT legacy_table_exists THEN
                RETURN;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM proposal_legacy_records
            WHERE proposal_id = ''
               OR proposal_id <> btrim(proposal_id)
               OR session_id = ''
               OR actor = ''
               OR action_type = ''
               OR status NOT IN (
                   'pending', 'approved', 'rejected', 'expired', 'failed'
               );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % malformed legacy proposal rows',
                    invalid_count;
            END IF;

            IF legacy_column_exists THEN
                SELECT count(*) INTO invalid_count
                FROM proposal_legacy_records AS legacy
                JOIN proposal_items AS item
                  ON item.legacy_proposal_id = legacy.proposal_id;
                IF invalid_count > 0 THEN
                    RAISE EXCEPTION
                        'canonical proposal cut refused: % proposal ids exist in both legacy stores',
                        invalid_count;
                END IF;
            END IF;

            SELECT count(*) - count(DISTINCT md5(proposal_id))
              INTO invalid_count
              FROM proposal_legacy_records;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: deterministic id collision';
            END IF;

            SELECT count(*) INTO invalid_count
            FROM proposal_legacy_records AS legacy
            WHERE EXISTS (
                      SELECT 1
                      FROM proposal_groups AS proposal_group
                      WHERE proposal_group.group_id =
                          'grp_legacy_' || md5(legacy.proposal_id)
                  )
               OR EXISTS (
                      SELECT 1
                      FROM proposal_items AS item
                      WHERE item.item_id =
                          'itm_legacy_' || md5(legacy.proposal_id)
                  )
               OR EXISTS (
                      SELECT 1
                      FROM proposal_revisions AS revision
                      WHERE revision.revision_id =
                          'rev_legacy_' || md5(legacy.proposal_id)
                  );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % deterministic ids already exist',
                    invalid_count;
            END IF;

            INSERT INTO proposal_groups (
                group_id,
                session_id,
                actor,
                kind,
                status,
                title,
                summary,
                version,
                created_at,
                approved_at,
                executed_at,
                expires_at
            )
            SELECT 'grp_legacy_' || md5(proposal_id),
                   session_id,
                   actor,
                   'proposal_group',
                   status,
                   summary,
                   summary,
                   1,
                   created_at,
                   approved_at,
                   executed_at,
                   CASE WHEN status = 'expired' THEN created_at ELSE NULL END
            FROM proposal_legacy_records;

            INSERT INTO proposal_items (
                item_id,
                group_id,
                display_order,
                action_type,
                status,
                current_revision_id,
                execution_result
            )
            SELECT 'itm_legacy_' || md5(proposal_id),
                   'grp_legacy_' || md5(proposal_id),
                   1,
                   action_type,
                   CASE WHEN status = 'expired' THEN 'superseded' ELSE status END,
                   'rev_legacy_' || md5(proposal_id),
                   execution_result
            FROM proposal_legacy_records;

            INSERT INTO proposal_revisions (
                revision_id,
                item_id,
                summary,
                details,
                impact_snapshot,
                payload,
                status,
                supersedes_revision_id,
                created_at
            )
            SELECT 'rev_legacy_' || md5(proposal_id),
                   'itm_legacy_' || md5(proposal_id),
                   summary,
                   details,
                   impact_snapshot,
                   payload,
                   CASE WHEN status = 'expired' THEN 'superseded' ELSE status END,
                   NULL,
                   created_at
            FROM proposal_legacy_records;

            INSERT INTO vestry_legacy_proposal_map (
                proposal_id, group_id, item_id, session_id, actor
            )
            SELECT proposal_id,
                   'grp_legacy_' || md5(proposal_id),
                   'itm_legacy_' || md5(proposal_id),
                   session_id,
                   actor
            FROM proposal_legacy_records;

            SELECT count(*) INTO invalid_count
            FROM proposal_legacy_records AS legacy
            LEFT JOIN proposal_groups AS proposal_group
              ON proposal_group.group_id =
                 'grp_legacy_' || md5(legacy.proposal_id)
            LEFT JOIN proposal_items AS item
              ON item.item_id = 'itm_legacy_' || md5(legacy.proposal_id)
             AND item.group_id = proposal_group.group_id
            LEFT JOIN proposal_revisions AS revision
              ON revision.revision_id =
                 'rev_legacy_' || md5(legacy.proposal_id)
             AND revision.item_id = item.item_id
            WHERE proposal_group.group_id IS NULL
               OR proposal_group.session_id IS DISTINCT FROM legacy.session_id
               OR proposal_group.actor IS DISTINCT FROM legacy.actor
               OR proposal_group.status IS DISTINCT FROM legacy.status
               OR proposal_group.created_at IS DISTINCT FROM legacy.created_at
               OR proposal_group.approved_at IS DISTINCT FROM legacy.approved_at
               OR proposal_group.executed_at IS DISTINCT FROM legacy.executed_at
               OR item.item_id IS NULL
               OR item.action_type IS DISTINCT FROM legacy.action_type
               OR item.status IS DISTINCT FROM
                  CASE WHEN legacy.status = 'expired'
                       THEN 'superseded' ELSE legacy.status END
               OR item.execution_result IS DISTINCT FROM legacy.execution_result
               OR revision.revision_id IS NULL
               OR revision.summary IS DISTINCT FROM legacy.summary
               OR revision.details IS DISTINCT FROM legacy.details
               OR revision.impact_snapshot IS DISTINCT FROM
                  legacy.impact_snapshot
               OR revision.payload IS DISTINCT FROM legacy.payload
               OR revision.status IS DISTINCT FROM
                  CASE WHEN legacy.status = 'expired'
                       THEN 'superseded' ELSE legacy.status END
               OR revision.created_at IS DISTINCT FROM legacy.created_at;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut rolled back: % legacy rows lack an exact group/item/revision projection',
                    invalid_count;
            END IF;
        END
        $$;

        CREATE OR REPLACE FUNCTION pg_temp.vestry_proposal_group_projection(
            target_group_id text
        ) RETURNS jsonb
        LANGUAGE SQL
        STABLE
        STRICT
        AS $projection$
            SELECT jsonb_build_object(
                'group_id', proposal_group.group_id,
                'kind', proposal_group.kind,
                'status', proposal_group.status,
                'title', proposal_group.title,
                'summary', proposal_group.summary,
                'version', proposal_group.version,
                'created_at', proposal_group.created_at,
                'approved_at', proposal_group.approved_at,
                'executed_at', proposal_group.executed_at,
                'expires_at', proposal_group.expires_at,
                'items', (
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'item_id', item.item_id,
                            'display_order', item.display_order,
                            'action_type', item.action_type,
                            'status', item.status,
                            'execution_result', item.execution_result,
                            'current_revision', jsonb_build_object(
                                'revision_id', revision.revision_id,
                                'supersedes_revision_id',
                                    revision.supersedes_revision_id,
                                'summary', revision.summary,
                                'details', revision.details,
                                'impact_snapshot',
                                    revision.impact_snapshot,
                                'payload', revision.payload,
                                'status', revision.status,
                                'created_at', revision.created_at
                            )
                        )
                        ORDER BY item.display_order
                    )
                    FROM proposal_items AS item
                    JOIN proposal_revisions AS revision
                      ON revision.revision_id = item.current_revision_id
                     AND revision.item_id = item.item_id
                    WHERE item.group_id = proposal_group.group_id
                )
            )
            FROM proposal_groups AS proposal_group
            WHERE proposal_group.group_id = target_group_id
              AND EXISTS (
                  SELECT 1
                  FROM proposal_items AS item
                  WHERE item.group_id = proposal_group.group_id
              )
              AND NOT EXISTS (
                  SELECT 1
                  FROM proposal_items AS item
                  LEFT JOIN proposal_revisions AS revision
                    ON revision.revision_id = item.current_revision_id
                   AND revision.item_id = item.item_id
                  WHERE item.group_id = proposal_group.group_id
                    AND revision.revision_id IS NULL
              )
        $projection$;

        DO $$
        DECLARE
            invalid_count bigint;
        BEGIN
            SELECT count(*) INTO invalid_count
            FROM vestry_legacy_proposal_map AS mapping
            LEFT JOIN proposal_groups AS proposal_group
              ON proposal_group.group_id = mapping.group_id
            LEFT JOIN proposal_items AS item
              ON item.item_id = mapping.item_id
             AND item.group_id = mapping.group_id
            WHERE proposal_group.group_id IS NULL
               OR item.item_id IS NULL
               OR COALESCE(btrim(mapping.session_id), '') = ''
               OR COALESCE(btrim(mapping.actor), '') = ''
               OR proposal_group.session_id IS DISTINCT FROM
                  mapping.session_id
               OR proposal_group.actor IS DISTINCT FROM mapping.actor
               OR pg_temp.vestry_proposal_group_projection(
                      mapping.group_id
                  ) IS NULL;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % mapped groups lack a complete API projection',
                    invalid_count;
            END IF;
        END
        $$;

        DO $$
        DECLARE
            invalid_count bigint;
        BEGIN
            IF to_regclass('memory.rag_conversations') IS NULL THEN
                RETURN;
            END IF;
            IF NOT EXISTS (
                SELECT 1
                FROM pg_attribute
                WHERE attrelid = to_regclass(
                    'memory.rag_conversations'
                )
                  AND attname = 'approvals'
                  AND NOT attisdropped
            ) THEN
                RETURN;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_conversations
            WHERE approvals IS NOT NULL
              AND jsonb_typeof(approvals) <> 'array';
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % conversation approval snapshots are not arrays',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_conversations AS conversation
            WHERE EXISTS (
                SELECT 1
                FROM jsonb_array_elements(
                    CASE WHEN jsonb_typeof(conversation.approvals) = 'array'
                         THEN conversation.approvals ELSE '[]'::jsonb END
                ) AS approval(value)
                WHERE jsonb_typeof(approval.value) <> 'object'
                   OR COALESCE(btrim(approval.value->>'proposal_id'), '') = ''
                   OR COALESCE(btrim(approval.value->>'action_type'), '') = ''
            );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % conversations contain malformed proposal approval snapshots',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_conversations AS conversation
            WHERE EXISTS (
                SELECT 1
                FROM jsonb_array_elements(
                    CASE WHEN jsonb_typeof(conversation.approvals) = 'array'
                         THEN conversation.approvals ELSE '[]'::jsonb END
                ) AS approval(value)
                GROUP BY approval.value->>'proposal_id'
                HAVING count(*) > 1
            );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % conversations contain duplicate proposal approvals',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_conversations
            WHERE jsonb_array_length(
                      CASE WHEN jsonb_typeof(approvals) = 'array'
                           THEN approvals ELSE '[]'::jsonb END
                  ) > 0
              AND (
                  interaction_metadata IS NOT NULL
                  AND jsonb_typeof(interaction_metadata) <> 'object'
                  OR interaction_metadata ? 'proposal_groups'
                     AND jsonb_typeof(
                         interaction_metadata->'proposal_groups'
                     ) <> 'array'
              );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % conversations have malformed interaction metadata',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_conversations AS conversation
            WHERE jsonb_array_length(
                      CASE WHEN jsonb_typeof(conversation.approvals) = 'array'
                           THEN conversation.approvals ELSE '[]'::jsonb END
                  ) > 0
              AND EXISTS (
                  SELECT 1
                  FROM jsonb_array_elements(
                      CASE
                          WHEN jsonb_typeof(
                              conversation.interaction_metadata
                              ->'proposal_groups'
                          ) = 'array'
                          THEN conversation.interaction_metadata
                               ->'proposal_groups'
                          ELSE '[]'::jsonb
                      END
                  ) AS existing_group(value)
                  LEFT JOIN proposal_groups AS proposal_group
                    ON proposal_group.group_id =
                       existing_group.value->>'group_id'
                  WHERE jsonb_typeof(existing_group.value) <> 'object'
                     OR COALESCE(
                         btrim(existing_group.value->>'group_id'), ''
                     ) = ''
                     OR proposal_group.group_id IS NULL
                     OR pg_temp.vestry_proposal_group_projection(
                            existing_group.value->>'group_id'
                        ) IS NULL
              );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % conversations reference malformed or missing proposal groups',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_conversations AS conversation
            WHERE jsonb_array_length(
                      CASE WHEN jsonb_typeof(conversation.approvals) = 'array'
                           THEN conversation.approvals ELSE '[]'::jsonb END
                  ) > 0
              AND EXISTS (
                  SELECT 1
                  FROM jsonb_array_elements(
                      CASE
                          WHEN jsonb_typeof(
                              conversation.interaction_metadata
                              ->'proposal_groups'
                          ) = 'array'
                          THEN conversation.interaction_metadata
                               ->'proposal_groups'
                          ELSE '[]'::jsonb
                      END
                  ) AS existing_group(value)
                  GROUP BY existing_group.value->>'group_id'
                  HAVING count(*) > 1
              );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % conversations contain duplicate proposal groups',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_conversations AS conversation
            CROSS JOIN LATERAL jsonb_array_elements(
                CASE WHEN jsonb_typeof(conversation.approvals) = 'array'
                     THEN conversation.approvals ELSE '[]'::jsonb END
            ) AS approval(value)
            LEFT JOIN vestry_legacy_proposal_map AS mapping
              ON mapping.proposal_id = approval.value->>'proposal_id'
            WHERE mapping.proposal_id IS NULL;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % conversation approval snapshots have no unique group mapping',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_conversations AS conversation
            CROSS JOIN LATERAL jsonb_array_elements(
                CASE WHEN jsonb_typeof(conversation.approvals) = 'array'
                     THEN conversation.approvals ELSE '[]'::jsonb END
            ) AS approval(value)
            JOIN vestry_legacy_proposal_map AS mapping
              ON mapping.proposal_id = approval.value->>'proposal_id'
            JOIN proposal_items AS item
              ON item.item_id = mapping.item_id
             AND item.group_id = mapping.group_id
            WHERE conversation.session_id IS DISTINCT FROM
                      mapping.session_id
               OR (
                   COALESCE(
                       btrim(to_jsonb(conversation)->>'user_id'), ''
                   ) <> ''
                   AND to_jsonb(conversation)->>'user_id' <>
                       mapping.actor
               )
               OR (
                   COALESCE(
                       btrim(
                           conversation.interaction_metadata->>'user_id'
                       ), ''
                   ) <> ''
                   AND conversation.interaction_metadata->>'user_id' <>
                       mapping.actor
               )
               OR approval.value->>'action_type' IS DISTINCT FROM
                  item.action_type;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % conversation approvals cross session, actor, or mapped-item identity',
                    invalid_count;
            END IF;

            UPDATE memory.rag_conversations AS conversation
            SET interaction_metadata = jsonb_set(
                COALESCE(conversation.interaction_metadata, '{}'::jsonb),
                '{proposal_groups}',
                (
                    SELECT COALESCE(
                        jsonb_agg(
                            candidate.value
                            ORDER BY candidate.source_order,
                                     candidate.value_order
                        ),
                        '[]'::jsonb
                    )
                    FROM (
                        SELECT CASE
                                   WHEN EXISTS (
                                       SELECT 1
                                       FROM jsonb_array_elements(
                                           conversation.approvals
                                       ) AS approval(value)
                                       JOIN vestry_legacy_proposal_map
                                            AS mapping
                                         ON mapping.proposal_id =
                                            approval.value->>'proposal_id'
                                       WHERE mapping.group_id =
                                             existing.value->>'group_id'
                                   )
                                   THEN pg_temp.vestry_proposal_group_projection(
                                       existing.value->>'group_id'
                                   )
                                   ELSE existing.value
                               END AS value,
                               0::integer AS source_order,
                               existing.ordinality AS value_order
                        FROM jsonb_array_elements(
                            CASE
                                WHEN jsonb_typeof(
                                    conversation.interaction_metadata
                                    ->'proposal_groups'
                                ) = 'array'
                                THEN conversation.interaction_metadata
                                     ->'proposal_groups'
                                ELSE '[]'::jsonb
                            END
                        ) WITH ORDINALITY AS existing(value, ordinality)
                        UNION ALL
                        SELECT pg_temp.vestry_proposal_group_projection(
                                   mapping.group_id
                               ) AS value,
                               1::integer AS source_order,
                               min(approval.ordinality) AS value_order
                        FROM jsonb_array_elements(conversation.approvals)
                             WITH ORDINALITY AS approval(value, ordinality)
                        JOIN vestry_legacy_proposal_map AS mapping
                          ON mapping.proposal_id =
                             approval.value->>'proposal_id'
                        WHERE NOT EXISTS (
                            SELECT 1
                            FROM jsonb_array_elements(
                                CASE
                                    WHEN jsonb_typeof(
                                        conversation.interaction_metadata
                                        ->'proposal_groups'
                                    ) = 'array'
                                    THEN conversation.interaction_metadata
                                         ->'proposal_groups'
                                    ELSE '[]'::jsonb
                                END
                            ) AS existing_group(value)
                            WHERE existing_group.value->>'group_id' =
                                  mapping.group_id
                        )
                        GROUP BY mapping.group_id
                    ) AS candidate
                ),
                true
            )
            WHERE jsonb_array_length(approvals) > 0;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_conversations AS conversation
            CROSS JOIN LATERAL jsonb_array_elements(conversation.approvals)
                AS approval(value)
            JOIN vestry_legacy_proposal_map AS mapping
              ON mapping.proposal_id = approval.value->>'proposal_id'
            WHERE NOT EXISTS (
                SELECT 1
                FROM jsonb_array_elements(
                    conversation.interaction_metadata->'proposal_groups'
                ) AS proposal_group(value)
                WHERE proposal_group.value IS NOT DISTINCT FROM
                      pg_temp.vestry_proposal_group_projection(
                          mapping.group_id
                      )
            );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut rolled back: % conversation approval snapshots lack an exact canonical group projection',
                    invalid_count;
            END IF;
        END
        $$;

        DO $$
        DECLARE
            invalid_count bigint;
        BEGIN
            IF to_regclass('memory.rag_memory_short') IS NULL THEN
                RETURN;
            END IF;
            IF NOT EXISTS (
                SELECT 1
                FROM pg_attribute
                WHERE attrelid = to_regclass(
                    'memory.rag_memory_short'
                )
                  AND attname = 'approvals'
                  AND NOT attisdropped
            ) THEN
                RETURN;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_memory_short
            WHERE approvals IS NOT NULL
              AND jsonb_typeof(approvals) <> 'array';
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % short-memory approval snapshots are not arrays',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_memory_short AS interaction
            WHERE EXISTS (
                SELECT 1
                FROM jsonb_array_elements(
                    CASE WHEN jsonb_typeof(interaction.approvals) = 'array'
                         THEN interaction.approvals ELSE '[]'::jsonb END
                ) AS approval(value)
                WHERE jsonb_typeof(approval.value) <> 'object'
                   OR COALESCE(btrim(approval.value->>'proposal_id'), '') = ''
                   OR COALESCE(btrim(approval.value->>'action_type'), '') = ''
            );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % short-memory rows contain malformed proposal approval snapshots',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_memory_short AS interaction
            WHERE EXISTS (
                SELECT 1
                FROM jsonb_array_elements(
                    CASE WHEN jsonb_typeof(interaction.approvals) = 'array'
                         THEN interaction.approvals ELSE '[]'::jsonb END
                ) AS approval(value)
                GROUP BY approval.value->>'proposal_id'
                HAVING count(*) > 1
            );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % short-memory rows contain duplicate proposal approvals',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_memory_short
            WHERE jsonb_array_length(
                      CASE WHEN jsonb_typeof(approvals) = 'array'
                           THEN approvals ELSE '[]'::jsonb END
                  ) > 0
              AND (
                  interaction_metadata IS NOT NULL
                  AND jsonb_typeof(interaction_metadata) <> 'object'
                  OR interaction_metadata ? 'proposal_groups'
                     AND jsonb_typeof(
                         interaction_metadata->'proposal_groups'
                     ) <> 'array'
              );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % short-memory rows have malformed interaction metadata',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_memory_short AS interaction
            WHERE jsonb_array_length(
                      CASE WHEN jsonb_typeof(interaction.approvals) = 'array'
                           THEN interaction.approvals ELSE '[]'::jsonb END
                  ) > 0
              AND EXISTS (
                  SELECT 1
                  FROM jsonb_array_elements(
                      CASE
                          WHEN jsonb_typeof(
                              interaction.interaction_metadata
                              ->'proposal_groups'
                          ) = 'array'
                          THEN interaction.interaction_metadata
                               ->'proposal_groups'
                          ELSE '[]'::jsonb
                      END
                  ) AS existing_group(value)
                  LEFT JOIN proposal_groups AS proposal_group
                    ON proposal_group.group_id =
                       existing_group.value->>'group_id'
                  WHERE jsonb_typeof(existing_group.value) <> 'object'
                     OR COALESCE(
                         btrim(existing_group.value->>'group_id'), ''
                     ) = ''
                     OR proposal_group.group_id IS NULL
                     OR pg_temp.vestry_proposal_group_projection(
                            existing_group.value->>'group_id'
                        ) IS NULL
              );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % short-memory rows reference malformed or missing proposal groups',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_memory_short AS interaction
            WHERE jsonb_array_length(
                      CASE WHEN jsonb_typeof(interaction.approvals) = 'array'
                           THEN interaction.approvals ELSE '[]'::jsonb END
                  ) > 0
              AND EXISTS (
                  SELECT 1
                  FROM jsonb_array_elements(
                      CASE
                          WHEN jsonb_typeof(
                              interaction.interaction_metadata
                              ->'proposal_groups'
                          ) = 'array'
                          THEN interaction.interaction_metadata
                               ->'proposal_groups'
                          ELSE '[]'::jsonb
                      END
                  ) AS existing_group(value)
                  GROUP BY existing_group.value->>'group_id'
                  HAVING count(*) > 1
              );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % short-memory rows contain duplicate proposal groups',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_memory_short AS interaction
            CROSS JOIN LATERAL jsonb_array_elements(
                CASE WHEN jsonb_typeof(interaction.approvals) = 'array'
                     THEN interaction.approvals ELSE '[]'::jsonb END
            ) AS approval(value)
            LEFT JOIN vestry_legacy_proposal_map AS mapping
              ON mapping.proposal_id = approval.value->>'proposal_id'
            WHERE mapping.proposal_id IS NULL;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % short-memory approval snapshots have no unique group mapping',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_memory_short AS interaction
            CROSS JOIN LATERAL jsonb_array_elements(
                CASE WHEN jsonb_typeof(interaction.approvals) = 'array'
                     THEN interaction.approvals ELSE '[]'::jsonb END
            ) AS approval(value)
            JOIN vestry_legacy_proposal_map AS mapping
              ON mapping.proposal_id = approval.value->>'proposal_id'
            JOIN proposal_items AS item
              ON item.item_id = mapping.item_id
             AND item.group_id = mapping.group_id
            WHERE interaction.session_id IS DISTINCT FROM
                      mapping.session_id
               OR (
                   COALESCE(
                       btrim(
                           interaction.interaction_metadata->>'user_id'
                       ), ''
                   ) <> ''
                   AND interaction.interaction_metadata->>'user_id' <>
                       mapping.actor
               )
               OR approval.value->>'action_type' IS DISTINCT FROM
                  item.action_type;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % short-memory approvals cross session, actor, or mapped-item identity',
                    invalid_count;
            END IF;

            UPDATE memory.rag_memory_short AS interaction
            SET interaction_metadata = jsonb_set(
                COALESCE(interaction.interaction_metadata, '{}'::jsonb),
                '{proposal_groups}',
                (
                    SELECT COALESCE(
                        jsonb_agg(
                            candidate.value
                            ORDER BY candidate.source_order,
                                     candidate.value_order
                        ),
                        '[]'::jsonb
                    )
                    FROM (
                        SELECT CASE
                                   WHEN EXISTS (
                                       SELECT 1
                                       FROM jsonb_array_elements(
                                           interaction.approvals
                                       ) AS approval(value)
                                       JOIN vestry_legacy_proposal_map
                                            AS mapping
                                         ON mapping.proposal_id =
                                            approval.value->>'proposal_id'
                                       WHERE mapping.group_id =
                                             existing.value->>'group_id'
                                   )
                                   THEN pg_temp.vestry_proposal_group_projection(
                                       existing.value->>'group_id'
                                   )
                                   ELSE existing.value
                               END AS value,
                               0::integer AS source_order,
                               existing.ordinality AS value_order
                        FROM jsonb_array_elements(
                            CASE
                                WHEN jsonb_typeof(
                                    interaction.interaction_metadata
                                    ->'proposal_groups'
                                ) = 'array'
                                THEN interaction.interaction_metadata
                                     ->'proposal_groups'
                                ELSE '[]'::jsonb
                            END
                        ) WITH ORDINALITY AS existing(value, ordinality)
                        UNION ALL
                        SELECT pg_temp.vestry_proposal_group_projection(
                                   mapping.group_id
                               ) AS value,
                               1::integer AS source_order,
                               min(approval.ordinality) AS value_order
                        FROM jsonb_array_elements(interaction.approvals)
                             WITH ORDINALITY AS approval(value, ordinality)
                        JOIN vestry_legacy_proposal_map AS mapping
                          ON mapping.proposal_id =
                             approval.value->>'proposal_id'
                        WHERE NOT EXISTS (
                            SELECT 1
                            FROM jsonb_array_elements(
                                CASE
                                    WHEN jsonb_typeof(
                                        interaction.interaction_metadata
                                        ->'proposal_groups'
                                    ) = 'array'
                                    THEN interaction.interaction_metadata
                                         ->'proposal_groups'
                                    ELSE '[]'::jsonb
                                END
                            ) AS existing_group(value)
                            WHERE existing_group.value->>'group_id' =
                                  mapping.group_id
                        )
                        GROUP BY mapping.group_id
                    ) AS candidate
                ),
                true
            )
            WHERE jsonb_array_length(approvals) > 0;

            SELECT count(*) INTO invalid_count
            FROM memory.rag_memory_short AS interaction
            CROSS JOIN LATERAL jsonb_array_elements(interaction.approvals)
                AS approval(value)
            JOIN vestry_legacy_proposal_map AS mapping
              ON mapping.proposal_id = approval.value->>'proposal_id'
            WHERE NOT EXISTS (
                SELECT 1
                FROM jsonb_array_elements(
                    interaction.interaction_metadata->'proposal_groups'
                ) AS proposal_group(value)
                WHERE proposal_group.value IS NOT DISTINCT FROM
                      pg_temp.vestry_proposal_group_projection(
                          mapping.group_id
                      )
            );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut rolled back: % short-memory approval snapshots lack an exact canonical group projection',
                    invalid_count;
            END IF;
        END
        $$;

        DROP INDEX IF EXISTS uq_proposal_items_legacy_proposal_id;
        ALTER TABLE proposal_items
            DROP COLUMN IF EXISTS legacy_proposal_id;
        DROP TABLE IF EXISTS proposal_legacy_records;

        DO $$
        BEGIN
            IF to_regclass('memory.rag_conversations') IS NOT NULL THEN
                EXECUTE
                    'ALTER TABLE memory.rag_conversations '
                    'DROP COLUMN IF EXISTS approvals';
            END IF;
            IF to_regclass('memory.rag_memory_short') IS NOT NULL THEN
                EXECUTE
                    'ALTER TABLE memory.rag_memory_short '
                    'DROP COLUMN IF EXISTS approvals';
            END IF;
        END
        $$;

        DO $$
        BEGIN
            IF to_regclass('proposal_legacy_records') IS NOT NULL
               OR EXISTS (
                   SELECT 1
                   FROM pg_attribute
                   WHERE attrelid = 'proposal_items'::regclass
                     AND attname = 'legacy_proposal_id'
                     AND NOT attisdropped
               )
               OR to_regclass(
                   'uq_proposal_items_legacy_proposal_id'
               ) IS NOT NULL THEN
                RAISE EXCEPTION
                    'canonical proposal cut rolled back: legacy proposal storage remains';
            END IF;
            IF to_regclass('memory.rag_conversations') IS NOT NULL
               AND EXISTS (
                   SELECT 1
                   FROM pg_attribute
                   WHERE attrelid = to_regclass(
                       'memory.rag_conversations'
                   )
                     AND attname = 'approvals'
                     AND NOT attisdropped
               ) THEN
                RAISE EXCEPTION
                    'canonical proposal cut rolled back: conversation approvals column remains';
            END IF;
            IF to_regclass('memory.rag_memory_short') IS NOT NULL
               AND EXISTS (
                   SELECT 1
                   FROM pg_attribute
                   WHERE attrelid = to_regclass(
                       'memory.rag_memory_short'
                   )
                     AND attname = 'approvals'
                     AND NOT attisdropped
               ) THEN
                RAISE EXCEPTION
                    'canonical proposal cut rolled back: short-memory approvals column remains';
            END IF;
        END
        $$;
        """
    )


def _install_proposal_integrity_gates() -> None:
    """Make proposal ownership and revision history database invariants."""

    _execute_sql_batch(
        """
        DO $$
        DECLARE
            invalid_count bigint;
        BEGIN
            SELECT count(*) INTO invalid_count
            FROM proposal_items AS item
            LEFT JOIN proposal_revisions AS revision
              ON revision.item_id = item.item_id
             AND revision.revision_id = item.current_revision_id
            WHERE revision.revision_id IS NULL
               OR revision.status IS DISTINCT FROM item.status;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % items lack an owned current revision with matching status',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM proposal_revisions AS revision
            LEFT JOIN proposal_revisions AS parent
              ON parent.item_id = revision.item_id
             AND parent.revision_id = revision.supersedes_revision_id
            WHERE revision.supersedes_revision_id IS NOT NULL
              AND (
                  parent.revision_id IS NULL
                  OR parent.created_at > revision.created_at
              );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % revisions have an invalid same-item predecessor',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM (
                SELECT item_id, supersedes_revision_id
                FROM proposal_revisions
                WHERE supersedes_revision_id IS NOT NULL
                GROUP BY item_id, supersedes_revision_id
                HAVING count(*) > 1
            ) AS branch;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % revision histories contain branches',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM proposal_items AS item
            WHERE (
                    SELECT count(*)
                    FROM proposal_revisions AS revision
                    WHERE revision.item_id = item.item_id
                      AND revision.supersedes_revision_id IS NULL
                  ) <> 1;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % proposal items lack one exact revision root',
                    invalid_count;
            END IF;

            WITH RECURSIVE reachable(item_id, revision_id) AS (
                SELECT item.item_id, item.current_revision_id
                FROM proposal_items AS item
                UNION
                SELECT reachable.item_id, revision.supersedes_revision_id
                FROM reachable
                JOIN proposal_revisions AS revision
                  ON revision.item_id = reachable.item_id
                 AND revision.revision_id = reachable.revision_id
                WHERE revision.supersedes_revision_id IS NOT NULL
            )
            SELECT count(*) INTO invalid_count
            FROM proposal_revisions AS revision
            LEFT JOIN reachable
              ON reachable.item_id = revision.item_id
             AND reachable.revision_id = revision.revision_id
            LEFT JOIN proposal_items AS item
              ON item.item_id = revision.item_id
            WHERE reachable.revision_id IS NULL
               OR (
                   revision.revision_id <> item.current_revision_id
                   AND revision.status <> 'superseded'
               );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % revisions are orphaned or non-current without superseded status',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM proposal_groups
            WHERE version < 1
               OR status NOT IN (
                   'pending', 'approved', 'partially_approved',
                   'rejected', 'expired', 'failed'
               );
            SELECT invalid_count + count(*) INTO invalid_count
            FROM proposal_items
            WHERE display_order < 1
               OR status NOT IN (
                   'pending', 'approved', 'rejected', 'failed', 'superseded'
               );
            SELECT invalid_count + count(*) INTO invalid_count
            FROM proposal_revisions
            WHERE status NOT IN (
                'pending', 'approved', 'rejected', 'failed', 'superseded'
            );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical proposal cut refused: % proposal rows violate status/order/version domains',
                    invalid_count;
            END IF;
        END
        $$;

        ALTER TABLE proposal_groups
            ADD CONSTRAINT ck_proposal_groups_status
            CHECK (status IN (
                'pending', 'approved', 'partially_approved',
                'rejected', 'expired', 'failed'
            )),
            ADD CONSTRAINT ck_proposal_groups_version_positive
            CHECK (version >= 1);

        ALTER TABLE proposal_items
            ADD CONSTRAINT ck_proposal_items_status
            CHECK (status IN (
                'pending', 'approved', 'rejected', 'failed', 'superseded'
            )),
            ADD CONSTRAINT ck_proposal_items_display_order_positive
            CHECK (display_order >= 1);

        ALTER TABLE proposal_revisions
            ADD CONSTRAINT ck_proposal_revisions_status
            CHECK (status IN (
                'pending', 'approved', 'rejected', 'failed', 'superseded'
            )),
            ADD CONSTRAINT uq_proposal_revisions_item_revision
            UNIQUE (item_id, revision_id);

        ALTER TABLE proposal_items
            ADD CONSTRAINT fk_proposal_items_current_revision_owner
            FOREIGN KEY (item_id, current_revision_id)
            REFERENCES proposal_revisions (item_id, revision_id)
            DEFERRABLE INITIALLY DEFERRED;

        ALTER TABLE proposal_revisions
            ADD CONSTRAINT fk_proposal_revisions_supersedes_owner
            FOREIGN KEY (item_id, supersedes_revision_id)
            REFERENCES proposal_revisions (item_id, revision_id)
            DEFERRABLE INITIALLY DEFERRED;

        CREATE OR REPLACE FUNCTION vestry_enforce_proposal_revision_append_only()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            purge_ledger_id text := NULLIF(
                current_setting(
                    'app.vestry_maintenance_purge_ledger_id', true
                ),
                ''
            );
            purge_authorized boolean := false;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                SELECT (
                    purge_ledger_id IS NOT NULL
                    AND (
                        COALESCE(
                            (
                                SELECT role_row.rolsuper
                                FROM pg_catalog.pg_roles AS role_row
                                WHERE role_row.rolname = session_user
                            ),
                            false
                        )
                        OR session_user IN (
                            'vestry_migration',
                            'vestry_ledger_maintenance'
                        )
                    )
                    AND (
                        SELECT count(*) = 1
                               AND min(ledger.id::text) = purge_ledger_id
                        FROM proposal_items AS item
                        JOIN proposal_groups AS proposal_group
                          ON proposal_group.group_id = item.group_id
                        JOIN ledgers AS ledger
                          ON ledger.owner_user_id::text = proposal_group.actor
                        WHERE item.item_id = OLD.item_id
                    )
                ) INTO purge_authorized;
                IF purge_authorized THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION
                    'proposal revisions are append-only; deletion is forbidden';
            END IF;
            IF NEW.revision_id IS DISTINCT FROM OLD.revision_id
               OR NEW.item_id IS DISTINCT FROM OLD.item_id
               OR NEW.summary IS DISTINCT FROM OLD.summary
               OR NEW.details IS DISTINCT FROM OLD.details
               OR NEW.impact_snapshot IS DISTINCT FROM OLD.impact_snapshot
               OR NEW.payload IS DISTINCT FROM OLD.payload
               OR NEW.supersedes_revision_id IS DISTINCT FROM
                  OLD.supersedes_revision_id
               OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                RAISE EXCEPTION
                    'proposal revision identity and content are append-only';
            END IF;
            IF NEW.status IS DISTINCT FROM OLD.status
               AND NOT (
                   OLD.status = 'pending'
                   AND NEW.status IN (
                       'approved', 'rejected', 'failed', 'superseded'
                   )
               ) THEN
                RAISE EXCEPTION
                    'proposal revision status transition is not monotonic';
            END IF;
            RETURN NEW;
        END
        $$;

        CREATE TRIGGER proposal_revisions_append_only
        BEFORE UPDATE OR DELETE ON proposal_revisions
        FOR EACH ROW
        EXECUTE FUNCTION vestry_enforce_proposal_revision_append_only();

        CREATE OR REPLACE FUNCTION vestry_validate_proposal_item_graph()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            target_item_id text := NEW.item_id;
            invalid_count bigint;
            revision_count bigint;
            reachable_count bigint;
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM proposal_items WHERE item_id = target_item_id
            ) THEN
                RETURN NULL;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM proposal_items AS item
            LEFT JOIN proposal_revisions AS revision
              ON revision.item_id = item.item_id
             AND revision.revision_id = item.current_revision_id
            WHERE item.item_id = target_item_id
              AND (
                  revision.revision_id IS NULL
                  OR revision.status IS DISTINCT FROM item.status
              );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'proposal item current revision ownership/status mismatch: %',
                    target_item_id;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM proposal_revisions
            WHERE item_id = target_item_id
              AND supersedes_revision_id IS NULL;
            IF invalid_count <> 1 THEN
                RAISE EXCEPTION
                    'proposal item must have one exact revision root: %',
                    target_item_id;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM (
                SELECT supersedes_revision_id
                FROM proposal_revisions
                WHERE item_id = target_item_id
                  AND supersedes_revision_id IS NOT NULL
                GROUP BY supersedes_revision_id
                HAVING count(*) > 1
            ) AS branch;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'proposal revision history cannot branch: %', target_item_id;
            END IF;

            SELECT count(*) INTO revision_count
            FROM proposal_revisions
            WHERE item_id = target_item_id;
            WITH RECURSIVE reachable(revision_id) AS (
                SELECT current_revision_id
                FROM proposal_items
                WHERE item_id = target_item_id
                UNION
                SELECT revision.supersedes_revision_id
                FROM reachable
                JOIN proposal_revisions AS revision
                  ON revision.item_id = target_item_id
                 AND revision.revision_id = reachable.revision_id
                WHERE revision.supersedes_revision_id IS NOT NULL
            )
            SELECT count(*) INTO reachable_count FROM reachable;
            IF reachable_count <> revision_count THEN
                RAISE EXCEPTION
                    'proposal revision history contains an orphan or cycle: %',
                    target_item_id;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM proposal_revisions AS revision
            JOIN proposal_items AS item
              ON item.item_id = revision.item_id
            WHERE revision.item_id = target_item_id
              AND revision.revision_id <> item.current_revision_id
              AND revision.status <> 'superseded';
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'non-current proposal revisions must be superseded: %',
                    target_item_id;
            END IF;
            RETURN NULL;
        END
        $$;

        CREATE CONSTRAINT TRIGGER proposal_items_graph_gate
        AFTER INSERT OR UPDATE ON proposal_items
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION vestry_validate_proposal_item_graph();

        CREATE CONSTRAINT TRIGGER proposal_revisions_graph_gate
        AFTER INSERT OR UPDATE ON proposal_revisions
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION vestry_validate_proposal_item_graph();
        """
    )


def _capture_old_semantics() -> None:
    """Snapshot current API semantics, exact balances, and row counts."""

    _execute_sql_batch(
        """
        -- Legacy edits could update the transaction projection without
        -- appending a Journal revision. Preserve the current user-visible
        -- description in the Journal that becomes the sole read model.
        UPDATE journal_entries AS journal
        SET description = transaction.description
        FROM transactions AS transaction
        WHERE transaction.journal_entry_id = journal.id
          AND journal.description IS DISTINCT FROM transaction.description;

        -- The hard cut intentionally canonicalizes the legacy business-tag
        -- vocabulary. Normalize the legacy projection before taking the
        -- semantic snapshot so the final verifier compares canonical API
        -- semantics with canonical API semantics rather than treating the
        -- planned vocabulary conversion as data loss.
        WITH expanded AS (
            SELECT transaction.id,
                   tag.ordinality,
                   CASE tag.value
                       WHEN 'fixed' THEN 'Fixed Expenses'
                       WHEN 'Fixed' THEN 'Fixed Expenses'
                       WHEN 'fixed expenses' THEN 'Fixed Expenses'
                       WHEN '固定' THEN 'Fixed Expenses'
                       WHEN '固定支出' THEN 'Fixed Expenses'
                       WHEN 'daily' THEN 'Daily Expenses'
                       WHEN 'Daily' THEN 'Daily Expenses'
                       WHEN 'daily expenses' THEN 'Daily Expenses'
                       WHEN '日常' THEN 'Daily Expenses'
                       WHEN '日常开支' THEN 'Daily Expenses'
                       WHEN 'exceptional' THEN 'Unexpected Expenses'
                       WHEN 'Exceptional' THEN 'Unexpected Expenses'
                       WHEN 'unexpected' THEN 'Unexpected Expenses'
                       WHEN 'Unexpected' THEN 'Unexpected Expenses'
                       WHEN 'unexpected expenses' THEN 'Unexpected Expenses'
                       WHEN '意外' THEN 'Unexpected Expenses'
                       WHEN '意外支出' THEN 'Unexpected Expenses'
                       WHEN 'subscription' THEN NULL
                       WHEN 'auto_post' THEN NULL
                       WHEN 'installment' THEN NULL
                       WHEN 'settle' THEN NULL
                       WHEN 'credit-card-payment' THEN NULL
                       WHEN '默认' THEN NULL
                       WHEN 'cookie_balance_update' THEN NULL
                       ELSE CASE
                           WHEN tag.value LIKE 'cookie_refund_of:%' THEN NULL
                           ELSE tag.value
                       END
                   END AS normalized
            FROM transactions AS transaction
            CROSS JOIN LATERAL jsonb_array_elements_text(transaction.tags)
                WITH ORDINALITY AS tag(value, ordinality)
        ), deduplicated AS (
            SELECT id, normalized, min(ordinality) AS first_ordinality
            FROM expanded
            WHERE normalized IS NOT NULL
            GROUP BY id, normalized
        ), normalized AS (
            SELECT transaction.id,
                   COALESCE(
                       jsonb_agg(
                           deduplicated.normalized
                           ORDER BY deduplicated.first_ordinality
                       ) FILTER (
                           WHERE deduplicated.normalized IS NOT NULL
                       ),
                       '[]'::jsonb
                   ) AS tags
            FROM transactions AS transaction
            LEFT JOIN deduplicated ON deduplicated.id = transaction.id
            GROUP BY transaction.id
        )
        UPDATE transactions AS transaction
        SET tags = normalized.tags
        FROM normalized
        WHERE normalized.id = transaction.id
          AND transaction.tags IS DISTINCT FROM normalized.tags;

        CREATE TEMP TABLE _vestry_transaction_semantic_before
        ON COMMIT DROP AS
        SELECT
            transaction.id,
            transaction.journal_entry_id AS old_journal_entry_id,
            jsonb_build_object(
                'ledger_id', transaction.ledger_id,
                'type', transaction.type,
                'amount', transaction.amount,
                'currency', transaction.currency,
                'date', transaction.date,
                'description', transaction.description,
                'account_id', transaction.account_id,
                'counter_account_id', transaction.counter_account_id,
                'category_id', transaction.category_id,
                'tags', transaction.tags,
                'external_ref', COALESCE(
                    journal.external_ref,
                    transaction.external_ref
                ),
                'source_type', lower(btrim(COALESCE(
                    NULLIF(btrim(journal.source_type), ''),
                    NULLIF(btrim(transaction.source_type), ''),
                    'transaction'
                ))),
                'source_id', CASE
                    WHEN lower(btrim(COALESCE(
                        NULLIF(btrim(journal.source_type), ''),
                        NULLIF(btrim(transaction.source_type), ''),
                        'transaction'
                    ))) = 'transaction'
                    THEN transaction.id::text
                    ELSE COALESCE(
                        NULLIF(btrim(journal.source_id), ''),
                        NULLIF(btrim(transaction.source_id), ''),
                        transaction.id::text
                    )
                END,
                'idempotency_key', transaction.idempotency_key,
                'request_fingerprint', transaction.request_fingerprint,
                'exclude_from_budget', transaction.exclude_from_budget,
                'exclude_from_ei', transaction.exclude_from_ei,
                'created_at', transaction.created_at
            ) AS semantic_row
        FROM transactions AS transaction
        LEFT JOIN journal_entries AS journal
          ON journal.id = transaction.journal_entry_id;

        CREATE TEMP TABLE _vestry_account_balance_before
        ON COMMIT DROP AS
        WITH legacy_delta AS (
            SELECT account.id AS account_id,
                   COALESCE(sum(
                       CASE transaction.type
                           WHEN 'income' THEN transaction.amount
                           WHEN 'expense' THEN -transaction.amount
                           WHEN 'transfer' THEN -transaction.amount
                           ELSE 0
                       END
                   ), 0) AS amount
            FROM accounts AS account
            LEFT JOIN transactions AS transaction
              ON transaction.account_id = account.id
             AND transaction.ledger_id = account.ledger_id
             AND transaction.journal_entry_id IS NULL
             AND (
                 account.opening_balance_as_of IS NULL
                 OR transaction.date > account.opening_balance_as_of
                 OR (
                     account.opening_balance_recorded_at IS NOT NULL
                     AND transaction.created_at
                         > account.opening_balance_recorded_at
                 )
             )
            GROUP BY account.id
        ), legacy_incoming AS (
            SELECT account.id AS account_id,
                   COALESCE(sum(transaction.amount), 0) AS amount
            FROM accounts AS account
            LEFT JOIN transactions AS transaction
              ON transaction.counter_account_id = account.id
             AND transaction.ledger_id = account.ledger_id
             AND transaction.journal_entry_id IS NULL
             AND transaction.type = 'transfer'
             AND (
                 account.opening_balance_as_of IS NULL
                 OR transaction.date > account.opening_balance_as_of
                 OR (
                     account.opening_balance_recorded_at IS NOT NULL
                     AND transaction.created_at
                         > account.opening_balance_recorded_at
                 )
             )
            GROUP BY account.id
        ), journal_current_delta AS (
            SELECT account.id AS account_id,
                   COALESCE(sum(posting.amount_signed), 0) AS amount
            FROM accounts AS account
            LEFT JOIN journal_entries AS journal
              ON journal.ledger_id = account.ledger_id
             AND journal.status = 'posted'
             AND (
                 account.opening_balance_as_of IS NULL
                 OR account.opening_balance_recorded_at IS NOT NULL
                 OR journal.occurred_at > account.opening_balance_as_of
             )
            LEFT JOIN postings AS posting
              ON posting.journal_entry_id = journal.id
             AND posting.account_id = account.id
            GROUP BY account.id
        ), journal_embedded_delta AS (
            SELECT account.id AS account_id,
                   COALESCE(sum(posting.amount_signed), 0) AS amount
            FROM accounts AS account
            LEFT JOIN journal_entries AS journal
              ON journal.ledger_id = account.ledger_id
             AND account.opening_balance_as_of IS NOT NULL
             AND account.opening_balance_recorded_at IS NOT NULL
             AND journal.occurred_at <= account.opening_balance_as_of
             AND journal.created_at <= account.opening_balance_recorded_at
             AND (
                 journal.status = 'posted'
                 OR journal.status_changed_at
                    > account.opening_balance_recorded_at
             )
            LEFT JOIN postings AS posting
              ON posting.journal_entry_id = journal.id
             AND posting.account_id = account.id
            GROUP BY account.id
        )
        SELECT account.id AS account_id,
               account.opening_balance
                 + legacy_delta.amount
                 + legacy_incoming.amount
                 + journal_current_delta.amount
                 - journal_embedded_delta.amount AS balance
        FROM accounts AS account
        JOIN legacy_delta ON legacy_delta.account_id = account.id
        JOIN legacy_incoming ON legacy_incoming.account_id = account.id
        JOIN journal_current_delta
          ON journal_current_delta.account_id = account.id
        JOIN journal_embedded_delta
          ON journal_embedded_delta.account_id = account.id;

        CREATE TEMP TABLE _vestry_transaction_counts_before
        ON COMMIT DROP AS
        SELECT
            (SELECT count(*) FROM transactions) AS transaction_count,
            (SELECT count(*) FROM journal_entries) AS journal_count,
            (SELECT count(*) FROM postings) AS posting_count,
            (
                SELECT count(*)
                FROM transactions
                WHERE journal_entry_id IS NULL
            ) AS journal_less_count,
            (
                SELECT count(*)
                FROM transactions
                WHERE journal_entry_id IS NULL
                  AND type = 'transfer'
            ) AS journal_less_transfer_count;
        """
    )


def _backfill_journals_and_roots() -> None:
    """Backfill deterministic Journals and attach every revision to one root."""

    op.add_column(
        "journal_entries",
        sa.Column("transaction_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "journal_entries",
        sa.Column("tags", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "journal_entries",
        sa.Column("exclude_from_budget", sa.Boolean(), nullable=True),
    )
    op.add_column(
        "journal_entries",
        sa.Column("exclude_from_ei", sa.Boolean(), nullable=True),
    )
    op.add_column(
        "postings",
        sa.Column("ledger_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "fx_execution_contexts",
        sa.Column("ledger_id", sa.Uuid(), nullable=True),
    )

    _execute_sql_batch(
        """
        CREATE TEMP TABLE _vestry_tx_journal_backfill (
            transaction_id uuid PRIMARY KEY,
            journal_id uuid NOT NULL UNIQUE
        ) ON COMMIT DROP;

        INSERT INTO _vestry_tx_journal_backfill (transaction_id, journal_id)
        SELECT transaction.id, gen_random_uuid()
        FROM transactions AS transaction
        WHERE transaction.journal_entry_id IS NULL;

        INSERT INTO journal_entries (
            id, ledger_id, transaction_id, entry_kind, occurred_at,
            description, primary_category_id, source_type, source_id,
            external_ref, status, tags, exclude_from_budget,
            exclude_from_ei, created_at
        )
        SELECT mapping.journal_id,
               transaction.ledger_id,
               transaction.id,
               transaction.type,
               transaction.date,
               transaction.description,
               transaction.category_id,
               COALESCE(
                   NULLIF(btrim(transaction.source_type), ''),
                   'transaction'
               ),
               COALESCE(
                   NULLIF(transaction.source_id, ''),
                   transaction.id::text
               ),
               transaction.external_ref,
               'posted',
               transaction.tags,
               transaction.exclude_from_budget,
               transaction.exclude_from_ei,
               transaction.created_at
        FROM _vestry_tx_journal_backfill AS mapping
        JOIN transactions AS transaction
          ON transaction.id = mapping.transaction_id;

        INSERT INTO postings (
            id, ledger_id, journal_entry_id, account_id, posting_role,
            amount_signed, currency, category_id, created_at
        )
        SELECT gen_random_uuid(),
               transaction.ledger_id,
               mapping.journal_id,
               transaction.account_id,
               CASE transaction.type
                   WHEN 'expense' THEN 'settlement'
                   WHEN 'income' THEN 'primary'
                   ELSE 'source'
               END,
               CASE transaction.type
                   WHEN 'income' THEN transaction.amount
                   ELSE -transaction.amount
               END,
               transaction.currency,
               NULL,
               transaction.created_at
        FROM _vestry_tx_journal_backfill AS mapping
        JOIN transactions AS transaction
          ON transaction.id = mapping.transaction_id;

        INSERT INTO postings (
            id, ledger_id, journal_entry_id, account_id, posting_role,
            amount_signed, currency, category_id, created_at
        )
        SELECT gen_random_uuid(),
               transaction.ledger_id,
               mapping.journal_id,
               transaction.counter_account_id,
               'destination',
               transaction.amount,
               transaction.currency,
               NULL,
               transaction.created_at
        FROM _vestry_tx_journal_backfill AS mapping
        JOIN transactions AS transaction
          ON transaction.id = mapping.transaction_id
        WHERE transaction.type = 'transfer';

        UPDATE transactions AS transaction
        SET journal_entry_id = mapping.journal_id
        FROM _vestry_tx_journal_backfill AS mapping
        WHERE mapping.transaction_id = transaction.id;

        UPDATE journal_entries AS journal
        SET transaction_id = transaction.id
        FROM transactions AS transaction
        WHERE transaction.journal_entry_id = journal.id;

        DO $$
        DECLARE invalid_count bigint;
        BEGIN
            WITH RECURSIVE lineage AS (
                SELECT journal.id,
                       journal.supersedes_journal_entry_id,
                       journal.transaction_id
                FROM journal_entries AS journal
                WHERE journal.transaction_id IS NOT NULL
                UNION ALL
                SELECT predecessor.id,
                       predecessor.supersedes_journal_entry_id,
                       lineage.transaction_id
                FROM lineage
                JOIN journal_entries AS predecessor
                  ON predecessor.id = lineage.supersedes_journal_entry_id
            )
            SELECT count(*) INTO invalid_count
            FROM (
                SELECT id
                FROM lineage
                GROUP BY id
                HAVING count(DISTINCT transaction_id) > 1
            ) AS conflict;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % Journal revisions are claimed by multiple roots',
                    invalid_count;
            END IF;
        END
        $$;

        WITH RECURSIVE lineage AS (
            SELECT journal.id,
                   journal.supersedes_journal_entry_id,
                   journal.transaction_id
            FROM journal_entries AS journal
            WHERE journal.transaction_id IS NOT NULL
            UNION ALL
            SELECT predecessor.id,
                   predecessor.supersedes_journal_entry_id,
                   lineage.transaction_id
            FROM lineage
            JOIN journal_entries AS predecessor
              ON predecessor.id = lineage.supersedes_journal_entry_id
        )
        UPDATE journal_entries AS journal
        SET transaction_id = lineage.transaction_id
        FROM lineage
        WHERE journal.id = lineage.id
          AND journal.transaction_id IS NULL;

        CREATE TEMP TABLE _vestry_orphan_journal_roots (
            leaf_journal_id uuid PRIMARY KEY,
            transaction_id uuid NOT NULL UNIQUE,
            tags jsonb NOT NULL,
            exclude_from_budget boolean NOT NULL,
            exclude_from_ei boolean NOT NULL
        ) ON COMMIT DROP;

        INSERT INTO _vestry_orphan_journal_roots (
            leaf_journal_id,
            transaction_id,
            tags,
            exclude_from_budget,
            exclude_from_ei
        )
        SELECT journal.id,
               CASE
                   WHEN COALESCE(btrim(journal.source_id), '')
                       ~* '{_UUID_PATTERN}'
                   THEN btrim(journal.source_id)::uuid
               END,
               event.payload->'tags',
               (event.payload->>'exclude_from_budget')::boolean,
               (event.payload->>'exclude_from_ei')::boolean
        FROM journal_entries AS journal
        JOIN LATERAL (
            SELECT outbox.payload
            FROM automation_event_outbox AS outbox
            WHERE outbox.ledger_id = journal.ledger_id
              AND outbox.event_type = 'ledger.transaction.deleted'
              AND outbox.source_ref =
                  'transaction:' || CASE
                      WHEN COALESCE(btrim(journal.source_id), '')
                          ~* '{_UUID_PATTERN}'
                      THEN btrim(journal.source_id)::uuid::text
                  END
              AND outbox.payload->>'id' = CASE
                  WHEN COALESCE(btrim(journal.source_id), '')
                      ~* '{_UUID_PATTERN}'
                  THEN btrim(journal.source_id)::uuid::text
              END
              AND outbox.payload->>'journal_entry_id' = journal.id::text
            ORDER BY outbox.occurred_at DESC, outbox.id DESC
            LIMIT 1
        ) AS event ON true
        WHERE journal.transaction_id IS NULL
          AND NOT EXISTS (
              SELECT 1
              FROM journal_entries AS successor
              WHERE successor.supersedes_journal_entry_id = journal.id
          );

        WITH RECURSIVE orphan_lineage AS (
            SELECT mapping.leaf_journal_id,
                   mapping.leaf_journal_id AS journal_id,
                   journal.supersedes_journal_entry_id,
                   mapping.transaction_id
            FROM _vestry_orphan_journal_roots AS mapping
            JOIN journal_entries AS journal
              ON journal.id = mapping.leaf_journal_id
            UNION ALL
            SELECT lineage.leaf_journal_id,
                   predecessor.id,
                   predecessor.supersedes_journal_entry_id,
                   lineage.transaction_id
            FROM orphan_lineage AS lineage
            JOIN journal_entries AS predecessor
              ON predecessor.id = lineage.supersedes_journal_entry_id
        ), chain_created AS (
            SELECT leaf_journal_id, min(journal.created_at) AS created_at
            FROM orphan_lineage AS lineage
            JOIN journal_entries AS journal ON journal.id = lineage.journal_id
            GROUP BY leaf_journal_id
        )
        INSERT INTO transactions (
            id, ledger_id, account_id, counter_account_id, category_id,
            journal_entry_id, amount, currency, type, date, description,
            tags, external_ref, source_type, source_id,
            idempotency_key, request_fingerprint,
            exclude_from_budget, exclude_from_ei, created_at
        )
        SELECT mapping.transaction_id,
               journal.ledger_id,
               source_posting.account_id,
               destination_posting.account_id,
               journal.primary_category_id,
               journal.id,
               abs(source_posting.amount_signed),
               source_posting.currency,
               CASE
                   WHEN journal.entry_kind = 'income' THEN 'income'
                   WHEN journal.entry_kind IN (
                       'transfer', 'fx_exchange', 'reconciliation'
                   ) THEN 'transfer'
                   ELSE 'expense'
               END,
               journal.occurred_at,
               journal.description,
               mapping.tags,
               journal.external_ref,
               'transaction',
               mapping.transaction_id::text,
               NULL,
               NULL,
               mapping.exclude_from_budget,
               mapping.exclude_from_ei,
               chain_created.created_at
        FROM _vestry_orphan_journal_roots AS mapping
        JOIN journal_entries AS journal
          ON journal.id = mapping.leaf_journal_id
        JOIN chain_created
          ON chain_created.leaf_journal_id = mapping.leaf_journal_id
        JOIN LATERAL (
            SELECT posting.*
            FROM postings AS posting
            WHERE posting.journal_entry_id = journal.id
              AND posting.posting_role IN ('source', 'settlement', 'primary')
            ORDER BY CASE posting.posting_role
                WHEN 'source' THEN 0
                WHEN 'settlement' THEN 1
                ELSE 2
            END
            LIMIT 1
        ) AS source_posting ON true
        LEFT JOIN LATERAL (
            SELECT posting.*
            FROM postings AS posting
            WHERE posting.journal_entry_id = journal.id
              AND posting.posting_role = 'destination'
            LIMIT 1
        ) AS destination_posting ON true;

        UPDATE journal_entries AS journal
        SET transaction_id = mapping.transaction_id
        FROM _vestry_orphan_journal_roots AS mapping
        WHERE journal.id = mapping.leaf_journal_id;

        WITH RECURSIVE lineage AS (
            SELECT journal.id,
                   journal.supersedes_journal_entry_id,
                   journal.transaction_id
            FROM journal_entries AS journal
            WHERE journal.id IN (
                SELECT leaf_journal_id
                FROM _vestry_orphan_journal_roots
            )
            UNION ALL
            SELECT predecessor.id,
                   predecessor.supersedes_journal_entry_id,
                   lineage.transaction_id
            FROM lineage
            JOIN journal_entries AS predecessor
              ON predecessor.id = lineage.supersedes_journal_entry_id
        )
        UPDATE journal_entries AS journal
        SET transaction_id = lineage.transaction_id
        FROM lineage
        WHERE journal.id = lineage.id
          AND journal.transaction_id IS NULL;

        UPDATE postings AS posting
        SET ledger_id = journal.ledger_id
        FROM journal_entries AS journal
        WHERE journal.id = posting.journal_entry_id;

        UPDATE fx_execution_contexts AS fx
        SET ledger_id = journal.ledger_id
        FROM journal_entries AS journal
        WHERE journal.id = fx.journal_entry_id;

        -- Old root classification applied to the whole aggregate. Snapshot that
        -- last known state into every imported revision; all future revisions
        -- append their own immutable copy.
        UPDATE journal_entries AS journal
        SET tags = transaction.tags,
            exclude_from_budget = transaction.exclude_from_budget,
            exclude_from_ei = transaction.exclude_from_ei
        FROM transactions AS transaction
        WHERE transaction.id = journal.transaction_id;

        -- Hard-cut the historical tag vocabulary at the data boundary. The
        -- runtime accepts only the three canonical business labels; source
        -- ownership now lives in entry_kind/source identity, never tags.
        DO $$
        DECLARE invalid_count bigint;
        BEGIN
            WITH mapped AS (
                SELECT journal.id,
                       CASE tag.value
                           WHEN 'Fixed Expenses' THEN 'Fixed Expenses'
                           WHEN 'fixed' THEN 'Fixed Expenses'
                           WHEN 'Fixed' THEN 'Fixed Expenses'
                           WHEN 'fixed expenses' THEN 'Fixed Expenses'
                           WHEN '固定' THEN 'Fixed Expenses'
                           WHEN '固定支出' THEN 'Fixed Expenses'
                           WHEN 'Daily Expenses' THEN 'Daily Expenses'
                           WHEN 'daily' THEN 'Daily Expenses'
                           WHEN 'Daily' THEN 'Daily Expenses'
                           WHEN 'daily expenses' THEN 'Daily Expenses'
                           WHEN '日常' THEN 'Daily Expenses'
                           WHEN '日常开支' THEN 'Daily Expenses'
                           WHEN 'Unexpected Expenses' THEN 'Unexpected Expenses'
                           WHEN 'exceptional' THEN 'Unexpected Expenses'
                           WHEN 'Exceptional' THEN 'Unexpected Expenses'
                           WHEN 'unexpected' THEN 'Unexpected Expenses'
                           WHEN 'Unexpected' THEN 'Unexpected Expenses'
                           WHEN 'unexpected expenses' THEN 'Unexpected Expenses'
                           WHEN '意外' THEN 'Unexpected Expenses'
                           WHEN '意外支出' THEN 'Unexpected Expenses'
                           ELSE NULL
                       END AS canonical
                FROM journal_entries AS journal
                CROSS JOIN LATERAL jsonb_array_elements_text(journal.tags)
                    AS tag(value)
            )
            SELECT count(*) INTO invalid_count
            FROM (
                SELECT id
                FROM mapped
                WHERE canonical IS NOT NULL
                GROUP BY id
                HAVING count(DISTINCT canonical) > 1
            ) AS conflicting;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % Journal revisions contain conflicting business tags',
                    invalid_count;
            END IF;
        END $$;

        WITH expanded AS (
            SELECT journal.id,
                   tag.ordinality,
                   CASE tag.value
                       WHEN 'fixed' THEN 'Fixed Expenses'
                       WHEN 'Fixed' THEN 'Fixed Expenses'
                       WHEN 'fixed expenses' THEN 'Fixed Expenses'
                       WHEN '固定' THEN 'Fixed Expenses'
                       WHEN '固定支出' THEN 'Fixed Expenses'
                       WHEN 'daily' THEN 'Daily Expenses'
                       WHEN 'Daily' THEN 'Daily Expenses'
                       WHEN 'daily expenses' THEN 'Daily Expenses'
                       WHEN '日常' THEN 'Daily Expenses'
                       WHEN '日常开支' THEN 'Daily Expenses'
                       WHEN 'exceptional' THEN 'Unexpected Expenses'
                       WHEN 'Exceptional' THEN 'Unexpected Expenses'
                       WHEN 'unexpected' THEN 'Unexpected Expenses'
                       WHEN 'Unexpected' THEN 'Unexpected Expenses'
                       WHEN 'unexpected expenses' THEN 'Unexpected Expenses'
                       WHEN '意外' THEN 'Unexpected Expenses'
                       WHEN '意外支出' THEN 'Unexpected Expenses'
                       WHEN 'subscription' THEN NULL
                       WHEN 'auto_post' THEN NULL
                       WHEN 'installment' THEN NULL
                       WHEN 'settle' THEN NULL
                       WHEN 'credit-card-payment' THEN NULL
                       WHEN '默认' THEN NULL
                       WHEN 'cookie_balance_update' THEN NULL
                       ELSE CASE
                           WHEN tag.value LIKE 'cookie_refund_of:%' THEN NULL
                           ELSE tag.value
                       END
                   END AS normalized
            FROM journal_entries AS journal
            CROSS JOIN LATERAL jsonb_array_elements_text(journal.tags)
                WITH ORDINALITY AS tag(value, ordinality)
        ), deduplicated AS (
            SELECT id, normalized, min(ordinality) AS first_ordinality
            FROM expanded
            WHERE normalized IS NOT NULL
            GROUP BY id, normalized
        ), normalized AS (
            SELECT journal.id,
                   COALESCE(
                       jsonb_agg(deduplicated.normalized ORDER BY deduplicated.first_ordinality)
                           FILTER (WHERE deduplicated.normalized IS NOT NULL),
                       '[]'::jsonb
                   ) AS tags
            FROM journal_entries AS journal
            LEFT JOIN deduplicated ON deduplicated.id = journal.id
            GROUP BY journal.id
        )
        UPDATE journal_entries AS journal
        SET tags = normalized.tags
        FROM normalized
        WHERE normalized.id = journal.id;

        UPDATE budgets
        SET scope_value = CASE scope_value
            WHEN 'fixed' THEN 'Fixed Expenses'
            WHEN 'Fixed' THEN 'Fixed Expenses'
            WHEN 'fixed expenses' THEN 'Fixed Expenses'
            WHEN '固定' THEN 'Fixed Expenses'
            WHEN '固定支出' THEN 'Fixed Expenses'
            WHEN 'daily' THEN 'Daily Expenses'
            WHEN 'Daily' THEN 'Daily Expenses'
            WHEN 'daily expenses' THEN 'Daily Expenses'
            WHEN '日常' THEN 'Daily Expenses'
            WHEN '日常开支' THEN 'Daily Expenses'
            WHEN 'exceptional' THEN 'Unexpected Expenses'
            WHEN 'Exceptional' THEN 'Unexpected Expenses'
            WHEN 'unexpected' THEN 'Unexpected Expenses'
            WHEN 'Unexpected' THEN 'Unexpected Expenses'
            WHEN 'unexpected expenses' THEN 'Unexpected Expenses'
            WHEN '意外' THEN 'Unexpected Expenses'
            WHEN '意外支出' THEN 'Unexpected Expenses'
            ELSE scope_value
        END
        WHERE scope_type = 'tag';

        -- The Journal already wins when both legacy projections contain an
        -- external reference. Fill only a missing current-revision value so
        -- dropping the aggregate projection cannot erase the selected value.
        UPDATE journal_entries AS journal
        SET external_ref = transaction.external_ref
        FROM transactions AS transaction
        WHERE transaction.journal_entry_id = journal.id
          AND journal.external_ref IS NULL
          AND transaction.external_ref IS NOT NULL;

        DO $$
        DECLARE invalid_count bigint;
        BEGIN
            SELECT count(*) INTO invalid_count
            FROM journal_entries
            WHERE transaction_id IS NULL
               OR tags IS NULL
               OR exclude_from_budget IS NULL
               OR exclude_from_ei IS NULL;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % Journal revisions remain unowned or unclassified',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM journal_entries AS journal
            CROSS JOIN LATERAL jsonb_array_elements_text(journal.tags) AS tag(value)
            WHERE tag.value IN (
                    'fixed', 'Fixed', 'fixed expenses', '固定', '固定支出',
                    'daily', 'Daily', 'daily expenses', '日常', '日常开支',
                    'exceptional', 'Exceptional', 'unexpected', 'Unexpected',
                    'unexpected expenses', '意外', '意外支出', 'subscription',
                    'auto_post', 'installment', 'settle', 'credit-card-payment',
                    '默认', 'cookie_balance_update'
                )
               OR tag.value LIKE 'cookie_refund_of:%';
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % retired transaction tags remain',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM budgets
            WHERE scope_type = 'tag'
              AND scope_value NOT IN (
                  'Fixed Expenses', 'Daily Expenses', 'Unexpected Expenses'
              );
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % tag budgets are not canonical',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM postings AS posting
            JOIN journal_entries AS journal
              ON journal.id = posting.journal_entry_id
            LEFT JOIN accounts AS account ON account.id = posting.account_id
            LEFT JOIN categories AS category ON category.id = posting.category_id
            WHERE posting.ledger_id IS NULL
               OR posting.ledger_id <> journal.ledger_id
               OR account.id IS NULL
               OR posting.ledger_id <> account.ledger_id
               OR (
                   posting.category_id IS NOT NULL
                   AND (
                       category.id IS NULL
                       OR category.ledger_id <> posting.ledger_id
                   )
               )
               OR posting.currency <> account.currency;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % Postings have invalid ledger, account, category, or currency ownership',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM fx_execution_contexts AS fx
            LEFT JOIN journal_entries AS journal
              ON journal.id = fx.journal_entry_id
            WHERE fx.ledger_id IS NULL
               OR journal.id IS NULL
               OR fx.ledger_id <> journal.ledger_id;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % FX contexts have invalid Journal ledger ownership',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM transactions AS transaction
            JOIN journal_entries AS journal
              ON journal.id = transaction.journal_entry_id
            WHERE journal.transaction_id <> transaction.id
               OR journal.ledger_id <> transaction.ledger_id;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % roots disagree with their current Journal owner',
                    invalid_count;
            END IF;

            SELECT count(*) INTO invalid_count
            FROM (
                SELECT transaction_id
                FROM journal_entries
                WHERE status = 'posted'
                GROUP BY transaction_id
                HAVING count(*) > 1
            ) AS duplicate;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % roots have multiple posted revisions',
                    invalid_count;
            END IF;
        END
        $$;
        """
    )


def _create_source_identity_table() -> None:
    """Move normalized provider occurrence identity out of Journal economics."""

    _execute_sql_batch(
        """
        CREATE TABLE transaction_source_identities (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            ledger_id uuid NOT NULL,
            transaction_id uuid NOT NULL,
            provider varchar(64) NOT NULL,
            source_account_id uuid NULL,
            entity_id varchar(255) NULL,
            external_id varchar(255) NOT NULL,
            is_primary boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_transaction_source_provider
                CHECK (btrim(provider) <> ''),
            CONSTRAINT ck_transaction_source_provider_canonical
                CHECK (provider = lower(btrim(provider))),
            CONSTRAINT ck_transaction_source_provider_not_manual
                CHECK (provider <> 'transaction'),
            CONSTRAINT ck_transaction_source_external_id
                CHECK (btrim(external_id) <> ''),
            CONSTRAINT ck_transaction_source_external_id_canonical
                CHECK (external_id = btrim(external_id)),
            CONSTRAINT ck_transaction_source_entity_id_canonical
                CHECK (
                    entity_id IS NULL
                    OR (
                        btrim(entity_id) <> ''
                        AND entity_id = btrim(entity_id)
                    )
                )
        );

        DO $$
        DECLARE invalid_count bigint;
        BEGIN
            WITH candidates AS (
                SELECT transaction.id AS transaction_id,
                       transaction.ledger_id,
                       lower(btrim(COALESCE(
                           NULLIF(btrim(journal.source_type), ''),
                           NULLIF(btrim(transaction.source_type), ''),
                           'transaction'
                       ))) AS provider,
                       transaction.account_id AS source_account_id,
                       COALESCE(
                           NULLIF(btrim(journal.source_id), ''),
                           NULLIF(btrim(transaction.source_id), '')
                       ) AS entity_id,
                       COALESCE(
                           NULLIF(btrim(transaction.idempotency_key), ''),
                           transaction.id::text
                       ) AS external_id
                FROM transactions AS transaction
                JOIN journal_entries AS journal
                  ON journal.id = transaction.journal_entry_id
                WHERE lower(btrim(COALESCE(
                    NULLIF(btrim(journal.source_type), ''),
                    NULLIF(btrim(transaction.source_type), ''),
                    'transaction'
                ))) <> 'transaction'
            )
            SELECT count(*) INTO invalid_count
            FROM candidates
            WHERE provider = ''
               OR provider <> lower(btrim(provider))
               OR length(provider) > 64
               OR length(COALESCE(entity_id, '')) > 255
               OR length(external_id) > 255;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % source identities exceed the canonical provider/entity/external contract',
                    invalid_count;
            END IF;

            WITH candidates AS (
                SELECT transaction.ledger_id,
                       lower(btrim(COALESCE(
                           NULLIF(btrim(journal.source_type), ''),
                           NULLIF(btrim(transaction.source_type), ''),
                           'transaction'
                       ))) AS provider,
                       transaction.account_id AS source_account_id,
                       COALESCE(
                           NULLIF(btrim(transaction.idempotency_key), ''),
                           transaction.id::text
                       ) AS external_id
                FROM transactions AS transaction
                JOIN journal_entries AS journal
                  ON journal.id = transaction.journal_entry_id
                WHERE lower(btrim(COALESCE(
                    NULLIF(btrim(journal.source_type), ''),
                    NULLIF(btrim(transaction.source_type), ''),
                    'transaction'
                ))) <> 'transaction'
            )
            SELECT count(*) INTO invalid_count
            FROM (
                SELECT ledger_id, provider, source_account_id, external_id
                FROM candidates
                GROUP BY ledger_id, provider, source_account_id, external_id
                HAVING count(*) > 1
            ) AS duplicate;
            IF invalid_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration refused: % normalized provider/account occurrence identities collide',
                    invalid_count;
            END IF;
        END
        $$;

        INSERT INTO transaction_source_identities (
            ledger_id, transaction_id, provider, source_account_id,
            entity_id, external_id, is_primary, created_at
        )
        SELECT transaction.ledger_id,
               transaction.id,
               lower(btrim(COALESCE(
                   NULLIF(btrim(journal.source_type), ''),
                   NULLIF(btrim(transaction.source_type), ''),
                   'transaction'
               ))),
               transaction.account_id,
               COALESCE(
                   NULLIF(btrim(journal.source_id), ''),
                   NULLIF(btrim(transaction.source_id), '')
               ),
               COALESCE(
                   NULLIF(btrim(transaction.idempotency_key), ''),
                   transaction.id::text
               ),
               true,
               transaction.created_at
        FROM transactions AS transaction
        JOIN journal_entries AS journal
          ON journal.id = transaction.journal_entry_id
        WHERE lower(btrim(COALESCE(
            NULLIF(btrim(journal.source_type), ''),
            NULLIF(btrim(transaction.source_type), ''),
            'transaction'
        ))) <> 'transaction';
        """
    )


def _replace_schema_and_create_view() -> None:
    """Install hard constraints, drop the projection columns, and add one view."""

    _execute_sql_batch(
        """
        ALTER TABLE accounts
            ADD CONSTRAINT ck_accounts_currency_iso
                CHECK (currency ~ '^[A-Z]{3}$');
        ALTER TABLE categories
            ADD CONSTRAINT uq_categories_ledger_id_id
                UNIQUE (ledger_id, id),
            ADD CONSTRAINT uq_categories_ledger_id_id_type
                UNIQUE (ledger_id, id, type);
        ALTER TABLE transactions
            ADD CONSTRAINT uq_transactions_ledger_id_id
            UNIQUE (ledger_id, id);

        ALTER TABLE journal_entries
            ALTER COLUMN transaction_id SET NOT NULL,
            ALTER COLUMN tags SET NOT NULL,
            ALTER COLUMN tags SET DEFAULT '[]'::jsonb,
            ALTER COLUMN exclude_from_budget SET NOT NULL,
            ALTER COLUMN exclude_from_budget SET DEFAULT false,
            ALTER COLUMN exclude_from_ei SET NOT NULL,
            ALTER COLUMN exclude_from_ei SET DEFAULT false,
            ADD CONSTRAINT uq_journal_entries_ledger_id_id
                UNIQUE (ledger_id, id),
            ADD CONSTRAINT uq_journal_entries_ledger_transaction_id
                UNIQUE (ledger_id, transaction_id, id),
            ADD CONSTRAINT ck_journal_entries_entry_kind_valid CHECK (
                entry_kind IN (
                    'expense', 'income', 'transfer', 'foreign_purchase',
                    'fx_exchange', 'subscription_charge',
                    'installment_charge', 'adjustment', 'reconciliation'
                )
            ),
            ADD CONSTRAINT ck_journal_entries_tags_array CHECK (
                jsonb_typeof(tags) = 'array'
            ),
            ADD CONSTRAINT ck_journal_entries_lifecycle_audit CHECK (
                (
                    status = 'posted'
                    AND status_changed_at IS NULL
                    AND status_change_reason IS NULL
                )
                OR (
                    status IN ('superseded', 'voided')
                    AND status_changed_at IS NOT NULL
                    AND COALESCE(btrim(status_change_reason), '') <> ''
                )
            );
        ALTER TABLE postings ALTER COLUMN ledger_id SET NOT NULL;
        ALTER TABLE fx_execution_contexts
            ALTER COLUMN ledger_id SET NOT NULL,
            ADD CONSTRAINT ck_fx_execution_currency_iso CHECK (
                original_currency ~ '^[A-Z]{3}$'
                AND settled_currency ~ '^[A-Z]{3}$'
                AND (
                    fee_currency IS NULL
                    OR fee_currency ~ '^[A-Z]{3}$'
                )
                AND (
                    gain_loss_currency IS NULL
                    OR gain_loss_currency ~ '^[A-Z]{3}$'
                )
            );

        ALTER TABLE postings
            ADD CONSTRAINT uq_postings_journal_role
                UNIQUE (journal_entry_id, posting_role),
            ADD CONSTRAINT ck_postings_role_valid CHECK (
                posting_role IN (
                    'settlement', 'primary', 'fx_fee',
                    'source', 'destination', 'transfer_fee'
                )
            ),
            ADD CONSTRAINT ck_postings_currency_iso CHECK (
                currency ~ '^[A-Z]{3}$'
            );

        ALTER TABLE categories
            DROP CONSTRAINT IF EXISTS categories_parent_id_fkey,
            ADD CONSTRAINT fk_categories_ledger_parent_type
                FOREIGN KEY (ledger_id, parent_id, type)
                REFERENCES categories (ledger_id, id, type)
                ON DELETE RESTRICT;

        ALTER TABLE journal_entries
            DROP CONSTRAINT IF EXISTS
                journal_entries_primary_category_id_fkey,
            DROP CONSTRAINT IF EXISTS
                journal_entries_supersedes_journal_entry_id_fkey,
            ADD CONSTRAINT fk_journal_entries_ledger_transaction
                FOREIGN KEY (ledger_id, transaction_id)
                REFERENCES transactions (ledger_id, id) ON DELETE RESTRICT,
            ADD CONSTRAINT fk_journal_entries_ledger_category
                FOREIGN KEY (ledger_id, primary_category_id)
                REFERENCES categories (ledger_id, id) ON DELETE RESTRICT,
            ADD CONSTRAINT fk_journal_entries_same_transaction_predecessor
                FOREIGN KEY (
                    ledger_id, transaction_id, supersedes_journal_entry_id
                ) REFERENCES journal_entries (
                    ledger_id, transaction_id, id
                ) ON DELETE RESTRICT;

        ALTER TABLE postings
            DROP CONSTRAINT IF EXISTS postings_journal_entry_id_fkey,
            DROP CONSTRAINT IF EXISTS postings_account_id_fkey,
            DROP CONSTRAINT IF EXISTS postings_category_id_fkey,
            ADD CONSTRAINT fk_postings_ledger_journal
                FOREIGN KEY (ledger_id, journal_entry_id)
                REFERENCES journal_entries (ledger_id, id)
                ON DELETE RESTRICT,
            ADD CONSTRAINT fk_postings_ledger_account
                FOREIGN KEY (ledger_id, account_id)
                REFERENCES accounts (ledger_id, id) ON DELETE RESTRICT,
            ADD CONSTRAINT fk_postings_ledger_category
                FOREIGN KEY (ledger_id, category_id)
                REFERENCES categories (ledger_id, id) ON DELETE RESTRICT;

        ALTER TABLE fx_execution_contexts
            DROP CONSTRAINT IF EXISTS
                fx_execution_contexts_journal_entry_id_fkey,
            ADD CONSTRAINT fk_fx_execution_ledger_journal
                FOREIGN KEY (ledger_id, journal_entry_id)
                REFERENCES journal_entries (ledger_id, id)
                ON DELETE RESTRICT;

        ALTER TABLE transaction_source_identities
            ADD CONSTRAINT fk_transaction_source_ledger_transaction
                FOREIGN KEY (ledger_id, transaction_id)
                REFERENCES transactions (ledger_id, id) ON DELETE RESTRICT,
            ADD CONSTRAINT fk_transaction_source_ledger_account
                FOREIGN KEY (ledger_id, source_account_id)
                REFERENCES accounts (ledger_id, id) ON DELETE RESTRICT;

        DROP INDEX IF EXISTS ix_ledgers_owner_user_id;
        ALTER TABLE ledgers
            ADD CONSTRAINT uq_ledgers_owner_user_id_singleton
                UNIQUE NULLS NOT DISTINCT (owner_user_id),
            ADD CONSTRAINT ck_ledgers_reporting_currency_iso
                CHECK (reporting_currency ~ '^[A-Z]{3}$');

        CREATE UNIQUE INDEX ux_journal_entries_current_transaction
            ON journal_entries (transaction_id)
            WHERE status = 'posted';
        CREATE INDEX ix_journal_entries_transaction_id
            ON journal_entries (transaction_id);
        CREATE INDEX ix_postings_ledger_id ON postings (ledger_id);
        CREATE INDEX ix_fx_execution_contexts_ledger_id
            ON fx_execution_contexts (ledger_id);
        CREATE INDEX ix_transaction_source_ledger_id
            ON transaction_source_identities (ledger_id);
        CREATE INDEX ix_transaction_source_transaction_id
            ON transaction_source_identities (transaction_id);
        CREATE INDEX ix_transaction_source_source_account_id
            ON transaction_source_identities (source_account_id);
        CREATE UNIQUE INDEX ux_transaction_source_scope
            ON transaction_source_identities (
                ledger_id, provider, source_account_id, external_id
            ) NULLS NOT DISTINCT;
        CREATE UNIQUE INDEX ux_transaction_source_primary
            ON transaction_source_identities (transaction_id)
            WHERE is_primary = true;

        DROP INDEX IF EXISTS ix_transactions_global_search;
        DROP INDEX IF EXISTS ix_transactions_description_trgm;
        CREATE INDEX ix_journal_entries_global_search
            ON journal_entries
            USING gin (lower(description) gin_trgm_ops);

        ALTER TABLE transactions
            DROP CONSTRAINT IF EXISTS transactions_account_id_fkey,
            DROP CONSTRAINT IF EXISTS transactions_counter_account_id_fkey,
            DROP CONSTRAINT IF EXISTS transactions_category_id_fkey,
            DROP CONSTRAINT IF EXISTS
                fk_transactions_journal_entry_id_journal_entries,
            DROP CONSTRAINT IF EXISTS ck_transactions_amount_positive;

        ALTER TABLE transactions
            DROP COLUMN account_id,
            DROP COLUMN counter_account_id,
            DROP COLUMN category_id,
            DROP COLUMN journal_entry_id,
            DROP COLUMN amount,
            DROP COLUMN currency,
            DROP COLUMN type,
            DROP COLUMN date,
            DROP COLUMN description,
            DROP COLUMN tags,
            DROP COLUMN external_ref,
            DROP COLUMN source_type,
            DROP COLUMN source_id,
            DROP COLUMN exclude_from_budget,
            DROP COLUMN exclude_from_ei;

        ALTER TABLE journal_entries
            DROP COLUMN source_type,
            DROP COLUMN source_id;

        CREATE VIEW current_transactions
        WITH (security_invoker = true, security_barrier = true)
        AS
        SELECT transaction.id,
               transaction.ledger_id,
               source_posting.account_id,
               destination_posting.account_id AS counter_account_id,
               journal.primary_category_id AS category_id,
               journal.id AS journal_entry_id,
               journal.entry_kind,
               abs(source_posting.amount_signed)::numeric(24, 4) AS amount,
               source_posting.currency,
               CASE
                   WHEN journal.entry_kind = 'income' THEN 'income'
                   WHEN journal.entry_kind IN (
                       'transfer', 'fx_exchange', 'reconciliation'
                   ) THEN 'transfer'
                   ELSE 'expense'
               END::varchar(32) AS type,
               journal.occurred_at AS date,
               journal.description,
               journal.tags,
               journal.external_ref,
               COALESCE(
                   source_identity.provider,
                   'transaction'
               )::varchar(64) AS source_type,
               COALESCE(
                   source_identity.entity_id,
                   transaction.id::text
               )::varchar(255) AS source_id,
               transaction.idempotency_key,
               transaction.request_fingerprint,
               journal.exclude_from_budget,
               journal.exclude_from_ei,
               transaction.created_at
        FROM transactions AS transaction
        JOIN journal_entries AS journal
          ON journal.transaction_id = transaction.id
         AND journal.ledger_id = transaction.ledger_id
         AND journal.status = 'posted'
        JOIN LATERAL (
            SELECT posting.account_id,
                   posting.amount_signed,
                   posting.currency
            FROM postings AS posting
            WHERE posting.journal_entry_id = journal.id
              AND posting.ledger_id = journal.ledger_id
              AND posting.posting_role IN (
                  'source', 'settlement', 'primary'
              )
            ORDER BY CASE posting.posting_role
                WHEN 'source' THEN 0
                WHEN 'settlement' THEN 1
                ELSE 2
            END
            LIMIT 1
        ) AS source_posting ON true
        LEFT JOIN postings AS destination_posting
          ON destination_posting.journal_entry_id = journal.id
         AND destination_posting.ledger_id = journal.ledger_id
         AND destination_posting.posting_role = 'destination'
        LEFT JOIN transaction_source_identities AS source_identity
          ON source_identity.transaction_id = transaction.id
         AND source_identity.ledger_id = transaction.ledger_id
         AND source_identity.is_primary = true;
        """
    )


def _install_shape_gate_and_rls() -> None:
    """Validate all history, then keep exact Journal shape invariant."""

    _execute_sql_batch(
        """
        CREATE OR REPLACE FUNCTION vestry_assert_transaction_shape(
            target_transaction_id uuid
        ) RETURNS void
        LANGUAGE plpgsql
        AS $$
        DECLARE
            root_journal_id uuid;
            journal_count bigint;
            root_count bigint;
            terminal_count bigint;
            posted_count bigint;
            terminal_voided_count bigint;
            reachable_count bigint;
            cycle_found boolean;
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM transactions
                WHERE id = target_transaction_id
            ) THEN
                RETURN;
            END IF;

            SELECT count(*),
                   count(*) FILTER (
                       WHERE supersedes_journal_entry_id IS NULL
                   ),
                   count(*) FILTER (
                       WHERE NOT EXISTS (
                           SELECT 1
                           FROM journal_entries AS successor
                           WHERE successor.supersedes_journal_entry_id =
                               journal.id
                       )
                   ),
                   count(*) FILTER (WHERE status = 'posted'),
                   count(*) FILTER (
                       WHERE status = 'voided'
                         AND NOT EXISTS (
                             SELECT 1
                             FROM journal_entries AS successor
                             WHERE successor.supersedes_journal_entry_id =
                                 journal.id
                         )
                   )
              INTO journal_count,
                   root_count,
                   terminal_count,
                   posted_count,
                   terminal_voided_count
              FROM journal_entries AS journal
             WHERE transaction_id = target_transaction_id;

            IF journal_count = 0
               OR root_count <> 1
               OR terminal_count <> 1
               OR NOT (
                   (posted_count = 1 AND terminal_voided_count = 0)
                   OR (posted_count = 0 AND terminal_voided_count = 1)
               ) THEN
                RAISE EXCEPTION
                    'transaction % must own one linear Journal chain with exactly one posted or voided terminal',
                    target_transaction_id;
            END IF;

            SELECT id INTO STRICT root_journal_id
            FROM journal_entries
            WHERE transaction_id = target_transaction_id
              AND supersedes_journal_entry_id IS NULL;

            WITH RECURSIVE chain AS (
                SELECT root_journal_id AS journal_id,
                       ARRAY[root_journal_id]::uuid[] AS path,
                       false AS cycle
                UNION ALL
                SELECT successor.id,
                       chain.path || successor.id,
                       successor.id = ANY(chain.path)
                FROM chain
                JOIN journal_entries AS successor
                  ON successor.supersedes_journal_entry_id = chain.journal_id
                 AND successor.transaction_id = target_transaction_id
                WHERE NOT chain.cycle
            )
            SELECT count(DISTINCT journal_id), COALESCE(bool_or(cycle), false)
              INTO reachable_count, cycle_found
              FROM chain;
            IF cycle_found OR reachable_count <> journal_count THEN
                RAISE EXCEPTION
                    'transaction % Journal lineage is cyclic or disconnected',
                    target_transaction_id;
            END IF;
        END
        $$;

        CREATE OR REPLACE FUNCTION vestry_assert_journal_shape(
            target_journal_id uuid
        ) RETURNS void
        LANGUAGE plpgsql
        AS $$
        DECLARE
            journal_row record;
            category_row record;
            source_row record;
            destination_row record;
            core_row record;
            fee_row record;
            fx_row record;
            total_count bigint;
            source_count bigint;
            destination_count bigint;
            settlement_count bigint;
            primary_count bigint;
            fx_fee_count bigint;
            transfer_fee_count bigint;
            fx_count bigint;
            successor_count bigint;
        BEGIN
            SELECT id, ledger_id, transaction_id, entry_kind,
                   primary_category_id, tags, status
              INTO journal_row
              FROM journal_entries
             WHERE id = target_journal_id;
            IF NOT FOUND THEN
                RETURN;
            END IF;

            IF journal_row.entry_kind NOT IN (
                'expense', 'income', 'transfer', 'foreign_purchase',
                'fx_exchange', 'subscription_charge',
                'installment_charge', 'adjustment', 'reconciliation'
            ) THEN
                RAISE EXCEPTION
                    'invalid entry_kind for Journal %', target_journal_id;
            END IF;

            IF jsonb_typeof(journal_row.tags) <> 'array' THEN
                RAISE EXCEPTION
                    'Journal % tags must be a JSON array', target_journal_id;
            END IF;
            IF EXISTS (
                SELECT 1
                FROM jsonb_array_elements(journal_row.tags) AS tag(value)
                WHERE jsonb_typeof(tag.value) <> 'string'
            ) THEN
                RAISE EXCEPTION
                    'Journal % tags must contain only strings', target_journal_id;
            END IF;
            IF EXISTS (
                SELECT 1
                FROM jsonb_array_elements_text(journal_row.tags) AS tag(value)
                WHERE btrim(tag.value) = ''
                   OR tag.value <> btrim(tag.value)
                   OR tag.value IN (
                       'fixed', 'Fixed', 'fixed expenses', '固定', '固定支出',
                       'daily', 'Daily', 'daily expenses', '日常', '日常开支',
                       'exceptional', 'Exceptional', 'unexpected', 'Unexpected',
                       'unexpected expenses', '意外', '意外支出', 'subscription',
                       'auto_post', 'installment', 'settle', 'credit-card-payment',
                       '默认', 'cookie_balance_update'
                   )
                   OR tag.value LIKE 'cookie_refund_of:%'
            ) THEN
                RAISE EXCEPTION
                    'Journal % contains a noncanonical transaction tag',
                    target_journal_id;
            END IF;
            IF (
                SELECT count(*)
                FROM jsonb_array_elements_text(journal_row.tags) AS tag(value)
            ) <> (
                SELECT count(DISTINCT tag.value)
                FROM jsonb_array_elements_text(journal_row.tags) AS tag(value)
            ) OR (
                SELECT count(*)
                FROM jsonb_array_elements_text(journal_row.tags) AS tag(value)
                WHERE tag.value IN (
                    'Fixed Expenses', 'Daily Expenses', 'Unexpected Expenses'
                )
            ) > 1 THEN
                RAISE EXCEPTION
                    'Journal % tags must be unique with at most one business tag',
                    target_journal_id;
            END IF;

            IF journal_row.primary_category_id IS NOT NULL THEN
                SELECT id, ledger_id, type
                  INTO category_row
                  FROM categories
                 WHERE id = journal_row.primary_category_id;
                IF NOT FOUND THEN
                    RAISE EXCEPTION
                        'Journal % primary category does not exist',
                        target_journal_id;
                END IF;
                IF category_row.ledger_id <> journal_row.ledger_id
                   OR category_row.type <> (
                       CASE WHEN journal_row.entry_kind = 'income'
                            THEN 'income' ELSE 'expense' END
                   )
                   OR EXISTS (
                       SELECT 1 FROM categories AS child
                       WHERE child.parent_id = journal_row.primary_category_id
                   ) THEN
                    RAISE EXCEPTION
                        'Journal % uses an invalid or non-leaf primary category',
                        target_journal_id;
                END IF;
            END IF;

            IF EXISTS (
                SELECT 1
                FROM postings AS posting
                LEFT JOIN accounts AS account
                  ON account.id = posting.account_id
                LEFT JOIN categories AS category
                  ON category.id = posting.category_id
                WHERE posting.journal_entry_id = target_journal_id
                  AND (
                      posting.ledger_id IS DISTINCT FROM journal_row.ledger_id
                      OR account.id IS NULL
                      OR account.ledger_id <> journal_row.ledger_id
                      OR posting.currency <> account.currency
                      OR posting.amount_signed = 0
                      OR posting.posting_role NOT IN (
                          'settlement', 'primary', 'fx_fee',
                          'source', 'destination', 'transfer_fee'
                      )
                      OR (
                          posting.posting_role IN (
                              'settlement', 'primary',
                              'source', 'destination'
                          )
                          AND posting.category_id IS NOT NULL
                      )
                      OR (
                          posting.posting_role IN ('fx_fee', 'transfer_fee')
                          AND posting.category_id IS NULL
                      )
                      OR (
                          posting.category_id IS NOT NULL
                          AND (
                              category.id IS NULL
                              OR category.ledger_id <> journal_row.ledger_id
                              OR category.type <> 'expense'
                              OR EXISTS (
                                  SELECT 1
                                  FROM categories AS child
                                  WHERE child.parent_id = category.id
                              )
                          )
                      )
                  )
            ) THEN
                RAISE EXCEPTION
                    'Journal % has a Posting with invalid ledger, account, currency, role, or category ownership',
                    target_journal_id;
            END IF;

            SELECT count(*),
                   count(*) FILTER (WHERE posting_role = 'source'),
                   count(*) FILTER (WHERE posting_role = 'destination'),
                   count(*) FILTER (WHERE posting_role = 'settlement'),
                   count(*) FILTER (WHERE posting_role = 'primary'),
                   count(*) FILTER (WHERE posting_role = 'fx_fee'),
                   count(*) FILTER (WHERE posting_role = 'transfer_fee')
              INTO total_count,
                   source_count,
                   destination_count,
                   settlement_count,
                   primary_count,
                   fx_fee_count,
                   transfer_fee_count
              FROM postings
             WHERE journal_entry_id = target_journal_id;

            IF journal_row.entry_kind IN (
                'transfer', 'fx_exchange', 'reconciliation'
            ) THEN
                IF source_count <> 1
                   OR destination_count <> 1
                   OR settlement_count <> 0
                   OR primary_count <> 0
                   OR fx_fee_count <> 0
                   OR transfer_fee_count NOT IN (0, 1)
                   OR total_count <> 2 + transfer_fee_count THEN
                    RAISE EXCEPTION
                        'invalid transfer-like Posting role set for Journal %',
                        target_journal_id;
                END IF;

                SELECT account_id, amount_signed, currency
                  INTO source_row
                  FROM postings
                 WHERE journal_entry_id = target_journal_id
                   AND posting_role = 'source';
                SELECT account_id, amount_signed, currency
                  INTO destination_row
                  FROM postings
                 WHERE journal_entry_id = target_journal_id
                   AND posting_role = 'destination';
                IF source_row.amount_signed >= 0
                   OR destination_row.amount_signed <= 0
                   OR source_row.account_id = destination_row.account_id THEN
                    RAISE EXCEPTION
                        'invalid transfer sign or account shape for Journal %',
                        target_journal_id;
                END IF;
                IF source_row.currency = destination_row.currency
                   AND abs(source_row.amount_signed)
                       <> abs(destination_row.amount_signed) THEN
                    RAISE EXCEPTION
                        'same-currency transfer amounts disagree for Journal %',
                        target_journal_id;
                END IF;

                IF transfer_fee_count = 1 THEN
                    SELECT account_id, amount_signed, currency
                      INTO fee_row
                      FROM postings
                     WHERE journal_entry_id = target_journal_id
                       AND posting_role = 'transfer_fee';
                    IF fee_row.amount_signed >= 0
                       OR fee_row.account_id <> source_row.account_id
                       OR fee_row.currency <> source_row.currency THEN
                        RAISE EXCEPTION
                            'invalid transfer fee shape for Journal %',
                            target_journal_id;
                    END IF;
                END IF;
            ELSIF journal_row.entry_kind = 'income' THEN
                IF primary_count <> 1
                   OR settlement_count <> 0
                   OR source_count <> 0
                   OR destination_count <> 0
                   OR transfer_fee_count <> 0
                   OR fx_fee_count NOT IN (0, 1)
                   OR total_count <> 1 + fx_fee_count THEN
                    RAISE EXCEPTION
                        'invalid income Posting role set for Journal %',
                        target_journal_id;
                END IF;
                SELECT account_id, amount_signed, currency
                  INTO core_row
                  FROM postings
                 WHERE journal_entry_id = target_journal_id
                   AND posting_role = 'primary';
                IF core_row.amount_signed <= 0 THEN
                    RAISE EXCEPTION
                        'income Posting must be positive for Journal %',
                        target_journal_id;
                END IF;
            ELSE
                IF settlement_count <> 1
                   OR primary_count <> 0
                   OR source_count <> 0
                   OR destination_count <> 0
                   OR transfer_fee_count <> 0
                   OR fx_fee_count NOT IN (0, 1)
                   OR total_count <> 1 + fx_fee_count THEN
                    RAISE EXCEPTION
                        'invalid expense Posting role set for Journal %',
                        target_journal_id;
                END IF;
                SELECT account_id, amount_signed, currency
                  INTO core_row
                  FROM postings
                 WHERE journal_entry_id = target_journal_id
                   AND posting_role = 'settlement';
                IF core_row.amount_signed >= 0 THEN
                    RAISE EXCEPTION
                        'expense Posting must be negative for Journal %',
                        target_journal_id;
                END IF;
            END IF;

            IF journal_row.entry_kind NOT IN (
                'transfer', 'fx_exchange', 'reconciliation'
            ) AND fx_fee_count = 1 THEN
                SELECT account_id, amount_signed, currency
                  INTO fee_row
                  FROM postings
                 WHERE journal_entry_id = target_journal_id
                   AND posting_role = 'fx_fee';
                IF fee_row.amount_signed >= 0
                   OR fee_row.account_id <> core_row.account_id
                   OR fee_row.currency <> core_row.currency THEN
                    RAISE EXCEPTION
                        'invalid FX fee shape for Journal %',
                        target_journal_id;
                END IF;
            END IF;

            SELECT count(*) INTO fx_count
            FROM fx_execution_contexts
            WHERE journal_entry_id = target_journal_id;
            IF fx_count > 1 THEN
                RAISE EXCEPTION
                    'Journal % has multiple FX execution contexts',
                    target_journal_id;
            END IF;

            IF fx_count = 1 THEN
                SELECT * INTO fx_row
                FROM fx_execution_contexts
                WHERE journal_entry_id = target_journal_id;
                IF fx_row.ledger_id <> journal_row.ledger_id
                   OR fx_row.original_amount <= 0
                   OR fx_row.settled_amount <= 0
                   OR fx_row.executed_rate <= 0
                   OR fx_row.rate_direction <> 'settled_per_original'
                   OR (
                       fx_row.source IS NOT NULL
                       AND (
                           COALESCE(btrim(fx_row.source), '') = ''
                           OR fx_row.source <> btrim(fx_row.source)
                       )
                   )
                   OR (
                       fx_row.fee_amount IS NULL
                       AND fx_row.fee_currency IS NOT NULL
                   )
                   OR (
                       fx_row.fee_amount IS NOT NULL
                       AND (
                           fx_row.fee_amount <= 0
                           OR fx_row.fee_currency IS NULL
                       )
                   )
                   OR (
                       fx_row.reference_rate IS NULL
                       AND fx_row.reference_rate_source IS NOT NULL
                   )
                   OR (
                       fx_row.reference_rate IS NOT NULL
                       AND (
                           fx_row.reference_rate <= 0
                           OR COALESCE(
                               btrim(fx_row.reference_rate_source), ''
                           ) = ''
                           OR fx_row.reference_rate_source <>
                              btrim(fx_row.reference_rate_source)
                       )
                   )
                   OR (
                       fx_row.gain_loss_amount IS NULL
                       AND fx_row.gain_loss_currency IS NOT NULL
                   )
                   OR (
                       fx_row.gain_loss_amount IS NOT NULL
                       AND (
                           fx_row.gain_loss_currency IS NULL
                           OR fx_row.gain_loss_currency <>
                              fx_row.settled_currency
                       )
                   ) THEN
                    RAISE EXCEPTION
                        'Journal % has an invalid FX execution shape',
                        target_journal_id;
                END IF;

                IF journal_row.entry_kind IN (
                    'transfer', 'fx_exchange', 'reconciliation'
                ) THEN
                    IF fx_row.original_amount <> abs(source_row.amount_signed)
                       OR fx_row.original_currency <> source_row.currency
                       OR fx_row.settled_amount <>
                           abs(destination_row.amount_signed)
                       OR fx_row.settled_currency <> destination_row.currency THEN
                        RAISE EXCEPTION
                            'Journal % FX context disagrees with transfer Postings',
                            target_journal_id;
                    END IF;
                    IF fx_row.fee_amount IS NULL THEN
                        IF transfer_fee_count <> 0 THEN
                            RAISE EXCEPTION
                                'Journal % has an unbound transfer fee Posting',
                                target_journal_id;
                        END IF;
                    ELSE
                        IF transfer_fee_count <> 1 THEN
                            RAISE EXCEPTION
                                'Journal % FX fee lacks one transfer fee Posting',
                                target_journal_id;
                        END IF;
                        SELECT account_id, amount_signed, currency
                          INTO fee_row
                          FROM postings
                         WHERE journal_entry_id = target_journal_id
                           AND posting_role = 'transfer_fee';
                        IF fx_row.fee_amount <> abs(fee_row.amount_signed)
                           OR fx_row.fee_currency <> fee_row.currency THEN
                            RAISE EXCEPTION
                                'Journal % FX fee disagrees with transfer fee Posting',
                                target_journal_id;
                        END IF;
                    END IF;
                ELSE
                    IF fx_row.settled_amount <> abs(core_row.amount_signed)
                       OR fx_row.settled_currency <> core_row.currency THEN
                        RAISE EXCEPTION
                            'Journal % FX context disagrees with account Postings',
                            target_journal_id;
                    END IF;
                    IF fx_row.fee_amount IS NULL THEN
                        IF fx_fee_count <> 0 THEN
                            RAISE EXCEPTION
                                'Journal % has an unbound FX fee Posting',
                                target_journal_id;
                        END IF;
                    ELSE
                        IF fx_fee_count <> 1 THEN
                            RAISE EXCEPTION
                                'Journal % FX fee lacks one FX fee Posting',
                                target_journal_id;
                        END IF;
                        SELECT account_id, amount_signed, currency
                          INTO fee_row
                          FROM postings
                         WHERE journal_entry_id = target_journal_id
                           AND posting_role = 'fx_fee';
                        IF fx_row.fee_amount <> abs(fee_row.amount_signed)
                           OR fx_row.fee_currency <> fee_row.currency THEN
                            RAISE EXCEPTION
                                'Journal % FX fee disagrees with FX fee Posting',
                                target_journal_id;
                        END IF;
                    END IF;
                END IF;
            ELSIF journal_row.entry_kind IN (
                'foreign_purchase', 'fx_exchange'
            ) THEN
                RAISE EXCEPTION
                    'Journal % requires a frozen FX execution context',
                    target_journal_id;
            ELSIF journal_row.entry_kind IN (
                'transfer', 'reconciliation'
            ) THEN
                IF source_row.currency <> destination_row.currency THEN
                    RAISE EXCEPTION
                        'Journal % requires a frozen FX execution context',
                        target_journal_id;
                END IF;
            END IF;

            SELECT count(*) INTO successor_count
            FROM journal_entries
            WHERE supersedes_journal_entry_id = target_journal_id;
            IF journal_row.status = 'superseded' AND successor_count <> 1 THEN
                RAISE EXCEPTION
                    'superseded Journal % must have exactly one successor',
                    target_journal_id;
            ELSIF journal_row.status IN ('posted', 'voided')
                  AND successor_count <> 0 THEN
                RAISE EXCEPTION
                    'posted/voided Journal % must be terminal',
                    target_journal_id;
            END IF;

            PERFORM vestry_assert_transaction_shape(
                journal_row.transaction_id
            );
        END
        $$;

        CREATE OR REPLACE FUNCTION vestry_maintenance_purge_is_authorized()
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $$
            SELECT COALESCE(
                    (
                        SELECT role_row.rolsuper
                        FROM pg_roles AS role_row
                        WHERE role_row.rolname = session_user
                    ),
                    false
                )
                OR session_user IN (
                    'vestry_migration',
                    'vestry_ledger_maintenance'
                )
        $$;

        CREATE OR REPLACE FUNCTION vestry_begin_ledger_purge(
            target_ledger_id uuid
        ) RETURNS uuid
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path FROM CURRENT
        AS $$
        DECLARE
            active_ledger_id text := NULLIF(
                current_setting(
                    'app.vestry_maintenance_purge_ledger_id', true
                ),
                ''
            );
        BEGIN
            IF target_ledger_id IS NULL THEN
                RAISE EXCEPTION 'maintenance purge requires a ledger id';
            END IF;
            IF NOT vestry_maintenance_purge_is_authorized() THEN
                RAISE EXCEPTION
                    'ledger maintenance purge requires a dedicated migration/maintenance database login'
                    USING ERRCODE = '42501';
            END IF;
            IF active_ledger_id IS NOT NULL
               AND active_ledger_id <> target_ledger_id::text THEN
                RAISE EXCEPTION
                    'maintenance purge transaction is already scoped to ledger %',
                    active_ledger_id
                    USING ERRCODE = '25001';
            END IF;

            PERFORM 1
            FROM ledgers
            WHERE id = target_ledger_id
            FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION
                    'maintenance purge ledger % does not exist',
                    target_ledger_id;
            END IF;

            PERFORM set_config(
                'app.vestry_maintenance_purge_ledger_id',
                target_ledger_id::text,
                true
            );
            RETURN target_ledger_id;
        END
        $$;

        COMMENT ON FUNCTION vestry_begin_ledger_purge(uuid) IS
            'Opens one transaction-local, ledger-scoped purge gate for a dedicated migration/maintenance DB login; call after BEGIN before ordered child deletion.';

        REVOKE ALL ON FUNCTION vestry_begin_ledger_purge(uuid) FROM PUBLIC;
        DO $$
        DECLARE
            role_name text;
        BEGIN
            FOREACH role_name IN ARRAY ARRAY[
                'vestry_migration',
                'vestry_ledger_maintenance'
            ] LOOP
                IF EXISTS (
                    SELECT 1
                    FROM pg_roles
                    WHERE rolname = role_name
                ) THEN
                    EXECUTE format(
                        'GRANT EXECUTE ON FUNCTION '
                        'vestry_begin_ledger_purge(uuid) TO %I',
                        role_name
                    );
                END IF;
            END LOOP;
            FOREACH role_name IN ARRAY ARRAY[
                'vestry_app', 'authenticated', 'anon'
            ] LOOP
                IF EXISTS (
                    SELECT 1
                    FROM pg_roles
                    WHERE rolname = role_name
                ) THEN
                    EXECUTE format(
                        'REVOKE ALL ON FUNCTION '
                        'vestry_begin_ledger_purge(uuid) FROM %I',
                        role_name
                    );
                END IF;
            END LOOP;
        END
        $$;

        CREATE OR REPLACE FUNCTION enforce_vestry_journal_revision_immutability()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF current_setting(
                       'app.vestry_maintenance_purge_ledger_id',
                       true
                   ) = OLD.ledger_id::text
                   AND vestry_maintenance_purge_is_authorized() THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION
                    'Journal revisions are immutable; void the current revision or use the restricted maintenance purge';
            END IF;
            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'posted'
                   OR NEW.status_changed_at IS NOT NULL
                   OR NEW.status_change_reason IS NOT NULL THEN
                    RAISE EXCEPTION
                        'new Journal revisions must begin posted without lifecycle metadata';
                END IF;
                RETURN NEW;
            END IF;

            IF NEW.id IS DISTINCT FROM OLD.id
               OR NEW.ledger_id IS DISTINCT FROM OLD.ledger_id
               OR NEW.transaction_id IS DISTINCT FROM OLD.transaction_id
               OR NEW.entry_kind IS DISTINCT FROM OLD.entry_kind
               OR NEW.occurred_at IS DISTINCT FROM OLD.occurred_at
               OR NEW.description IS DISTINCT FROM OLD.description
               OR NEW.primary_category_id IS DISTINCT FROM OLD.primary_category_id
               OR NEW.external_ref IS DISTINCT FROM OLD.external_ref
               OR NEW.tags IS DISTINCT FROM OLD.tags
               OR NEW.exclude_from_budget IS DISTINCT FROM OLD.exclude_from_budget
               OR NEW.exclude_from_ei IS DISTINCT FROM OLD.exclude_from_ei
               OR NEW.supersedes_journal_entry_id IS DISTINCT FROM
                  OLD.supersedes_journal_entry_id
               OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                RAISE EXCEPTION
                    'Journal revision economics and classification are immutable; append a successor revision';
            END IF;

            IF NEW.status IS DISTINCT FROM OLD.status THEN
                IF OLD.status <> 'posted'
                   OR NEW.status NOT IN ('superseded', 'voided')
                   OR NEW.status_changed_at IS NULL
                   OR NEW.status_changed_at IS NOT DISTINCT FROM
                      OLD.status_changed_at
                   OR COALESCE(btrim(NEW.status_change_reason), '') = ''
                   OR NEW.status_change_reason IS NOT DISTINCT FROM
                      OLD.status_change_reason THEN
                    RAISE EXCEPTION
                        'Journal lifecycle only permits posted to superseded/voided with new audit metadata';
                END IF;
            ELSIF NEW.status_changed_at IS DISTINCT FROM OLD.status_changed_at
               OR NEW.status_change_reason IS DISTINCT FROM
                  OLD.status_change_reason THEN
                RAISE EXCEPTION
                    'Journal lifecycle metadata is immutable without a status transition';
            END IF;
            RETURN NEW;
        END
        $$;

        CREATE OR REPLACE FUNCTION reject_vestry_immutable_row_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE'
               AND current_setting(
                   'app.vestry_maintenance_purge_ledger_id',
                   true
               ) = OLD.ledger_id::text
               AND vestry_maintenance_purge_is_authorized() THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION
                '% rows are immutable; append a Journal revision instead',
                TG_TABLE_NAME;
        END
        $$;

        CREATE TRIGGER journal_entries_revision_immutability
        BEFORE INSERT OR UPDATE OR DELETE ON journal_entries
        FOR EACH ROW
        EXECUTE FUNCTION enforce_vestry_journal_revision_immutability();

        CREATE TRIGGER transactions_aggregate_immutability
        BEFORE UPDATE OR DELETE ON transactions
        FOR EACH ROW
        EXECUTE FUNCTION reject_vestry_immutable_row_mutation();

        CREATE TRIGGER postings_revision_immutability
        BEFORE UPDATE OR DELETE ON postings
        FOR EACH ROW
        EXECUTE FUNCTION reject_vestry_immutable_row_mutation();

        CREATE TRIGGER fx_execution_contexts_revision_immutability
        BEFORE UPDATE OR DELETE ON fx_execution_contexts
        FOR EACH ROW
        EXECUTE FUNCTION reject_vestry_immutable_row_mutation();

        CREATE TRIGGER transaction_source_identity_immutability
        BEFORE UPDATE OR DELETE ON transaction_source_identities
        FOR EACH ROW
        EXECUTE FUNCTION reject_vestry_immutable_row_mutation();

        CREATE OR REPLACE FUNCTION enforce_vestry_transaction_shape()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                PERFORM vestry_assert_transaction_shape(OLD.id);
            ELSE
                PERFORM vestry_assert_transaction_shape(NEW.id);
            END IF;
            RETURN NULL;
        END
        $$;

        CREATE OR REPLACE FUNCTION enforce_vestry_posting_journal_shape()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                PERFORM vestry_assert_journal_shape(OLD.journal_entry_id);
            ELSIF TG_OP = 'UPDATE' THEN
                PERFORM vestry_assert_journal_shape(OLD.journal_entry_id);
                IF NEW.journal_entry_id <> OLD.journal_entry_id THEN
                    PERFORM vestry_assert_journal_shape(NEW.journal_entry_id);
                END IF;
            ELSE
                PERFORM vestry_assert_journal_shape(NEW.journal_entry_id);
            END IF;
            RETURN NULL;
        END
        $$;

        CREATE OR REPLACE FUNCTION enforce_vestry_journal_shape()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                PERFORM vestry_assert_journal_shape(OLD.id);
                PERFORM vestry_assert_transaction_shape(OLD.transaction_id);
            ELSE
                PERFORM vestry_assert_journal_shape(NEW.id);
            END IF;
            RETURN NULL;
        END
        $$;

        CREATE OR REPLACE FUNCTION enforce_vestry_fx_journal_shape()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF EXISTS (
                    SELECT 1 FROM journal_entries
                    WHERE id = OLD.journal_entry_id
                ) THEN
                    RAISE EXCEPTION
                        'FX execution context is immutable while its Journal exists';
                END IF;
            ELSIF TG_OP = 'UPDATE' THEN
                PERFORM vestry_assert_journal_shape(OLD.journal_entry_id);
                IF NEW.journal_entry_id <> OLD.journal_entry_id THEN
                    PERFORM vestry_assert_journal_shape(NEW.journal_entry_id);
                END IF;
            ELSE
                PERFORM vestry_assert_journal_shape(NEW.journal_entry_id);
            END IF;
            RETURN NULL;
        END
        $$;

        CREATE OR REPLACE FUNCTION enforce_vestry_account_journal_shape()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            affected_account_ids uuid[];
            target_journal_id uuid;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                affected_account_ids := ARRAY[OLD.id];
            ELSIF TG_OP = 'UPDATE' THEN
                IF NEW.id IS NOT DISTINCT FROM OLD.id
                   AND NEW.ledger_id IS NOT DISTINCT FROM OLD.ledger_id
                   AND NEW.currency IS NOT DISTINCT FROM OLD.currency THEN
                    RETURN NULL;
                END IF;
                affected_account_ids := ARRAY[OLD.id, NEW.id];
            ELSE
                affected_account_ids := ARRAY[NEW.id];
            END IF;

            FOR target_journal_id IN
                SELECT DISTINCT posting.journal_entry_id
                FROM postings AS posting
                WHERE posting.account_id = ANY(affected_account_ids)
            LOOP
                PERFORM vestry_assert_journal_shape(target_journal_id);
            END LOOP;
            RETURN NULL;
        END
        $$;

        CREATE OR REPLACE FUNCTION enforce_vestry_category_journal_shape()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            affected_category_ids uuid[];
            target_journal_id uuid;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                affected_category_ids := array_remove(
                    ARRAY[OLD.id, OLD.parent_id], NULL
                );
            ELSIF TG_OP = 'UPDATE' THEN
                IF NEW.id IS NOT DISTINCT FROM OLD.id
                   AND NEW.ledger_id IS NOT DISTINCT FROM OLD.ledger_id
                   AND NEW.parent_id IS NOT DISTINCT FROM OLD.parent_id
                   AND NEW.type IS NOT DISTINCT FROM OLD.type THEN
                    RETURN NULL;
                END IF;
                affected_category_ids := array_remove(
                    ARRAY[
                        OLD.id, OLD.parent_id,
                        NEW.id, NEW.parent_id
                    ],
                    NULL
                );
            ELSE
                affected_category_ids := array_remove(
                    ARRAY[NEW.id, NEW.parent_id], NULL
                );
            END IF;

            FOR target_journal_id IN
                SELECT journal.id
                FROM journal_entries AS journal
                WHERE journal.primary_category_id = ANY(
                    affected_category_ids
                )
                UNION
                SELECT posting.journal_entry_id
                FROM postings AS posting
                WHERE posting.category_id = ANY(affected_category_ids)
            LOOP
                PERFORM vestry_assert_journal_shape(target_journal_id);
            END LOOP;
            RETURN NULL;
        END
        $$;

        DO $$
        DECLARE target_id uuid;
        BEGIN
            FOR target_id IN SELECT id FROM journal_entries LOOP
                PERFORM vestry_assert_journal_shape(target_id);
            END LOOP;
            FOR target_id IN SELECT id FROM transactions LOOP
                PERFORM vestry_assert_transaction_shape(target_id);
            END LOOP;
        END
        $$;

        CREATE CONSTRAINT TRIGGER postings_journal_shape_gate
        AFTER INSERT OR UPDATE OR DELETE ON postings
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION enforce_vestry_posting_journal_shape();

        CREATE CONSTRAINT TRIGGER transactions_journal_shape_gate
        AFTER INSERT OR UPDATE OR DELETE ON transactions
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION enforce_vestry_transaction_shape();

        CREATE CONSTRAINT TRIGGER journal_entries_shape_gate
        AFTER INSERT OR UPDATE OR DELETE ON journal_entries
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION enforce_vestry_journal_shape();

        CREATE CONSTRAINT TRIGGER fx_execution_contexts_shape_gate
        AFTER INSERT OR UPDATE OR DELETE ON fx_execution_contexts
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION enforce_vestry_fx_journal_shape();

        CREATE CONSTRAINT TRIGGER accounts_journal_shape_gate
        AFTER INSERT OR UPDATE OR DELETE ON accounts
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION enforce_vestry_account_journal_shape();

        CREATE CONSTRAINT TRIGGER categories_journal_shape_gate
        AFTER INSERT OR UPDATE OR DELETE ON categories
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION enforce_vestry_category_journal_shape();

        ALTER TABLE transaction_source_identities
            ENABLE ROW LEVEL SECURITY;
        CREATE POLICY transaction_source_identities_owner_all
            ON transaction_source_identities FOR ALL
            USING (current_user_owns_ledger(ledger_id))
            WITH CHECK (current_user_owns_ledger(ledger_id));

        DO $$
        DECLARE
            role_name text;
        BEGIN
            -- security_invoker views check the caller's privileges on every
            -- underlying relation. Grant the complete read closure explicitly;
            -- relying on role-owner default privileges makes the view work in
            -- one deployment topology and fail with permission denied in
            -- another.
            FOREACH role_name IN ARRAY ARRAY[
                'vestry_app', 'authenticated', 'anon'
            ] LOOP
                IF EXISTS (
                    SELECT 1 FROM pg_roles WHERE rolname = role_name
                ) THEN
                    EXECUTE format(
                        'GRANT SELECT ON ledgers, transactions, '
                        'journal_entries, postings, '
                        'transaction_source_identities, '
                        'current_transactions TO %I',
                        role_name
                    );
                END IF;
            END LOOP;

            FOREACH role_name IN ARRAY ARRAY[
                'vestry_app', 'authenticated'
            ] LOOP
                IF EXISTS (
                    SELECT 1 FROM pg_roles WHERE rolname = role_name
                ) THEN
                    EXECUTE format(
                        'GRANT INSERT ON transaction_source_identities TO %I',
                        role_name
                    );
                END IF;
            END LOOP;
        END
        $$;
        """
    )

    bind = op.get_bind()
    schema_name = bind.execute(sa.text("SELECT current_schema()")).scalar_one()
    schema_identifier = bind.dialect.identifier_preparer.quote_schema(
        schema_name
    )
    op.execute(
        sa.text(
            "ALTER FUNCTION "
            f"{schema_identifier}.vestry_begin_ledger_purge(uuid) "
            "SET search_path TO pg_catalog, "
            f"{schema_identifier}, pg_temp"
        )
    )


def _verify_new_semantics() -> None:
    """Prove the cut preserved current rows, balances, IDs, and row topology."""

    _execute_sql_batch(
        """
        DO $$
        DECLARE
            mismatch_count bigint;
            expected_count bigint;
            actual_count bigint;
        BEGIN
            SELECT count(*) INTO mismatch_count
            FROM _vestry_transaction_semantic_before AS before
            FULL JOIN (
                SELECT current.id,
                       current.journal_entry_id,
                       jsonb_build_object(
                           'ledger_id', current.ledger_id,
                           'type', current.type,
                           'amount', current.amount,
                           'currency', current.currency,
                           'date', current.date,
                           'description', current.description,
                           'account_id', current.account_id,
                           'counter_account_id',
                               current.counter_account_id,
                           'category_id', current.category_id,
                           'tags', current.tags,
                           'external_ref', current.external_ref,
                           'source_type', current.source_type,
                           'source_id', current.source_id,
                           'idempotency_key', current.idempotency_key,
                           'request_fingerprint',
                               current.request_fingerprint,
                           'exclude_from_budget',
                               current.exclude_from_budget,
                           'exclude_from_ei', current.exclude_from_ei,
                           'created_at', current.created_at
                       ) AS semantic_row
                FROM current_transactions AS current
            ) AS after USING (id)
            WHERE before.id IS NULL
               OR after.id IS NULL
               OR before.semantic_row IS DISTINCT FROM after.semantic_row
               OR (
                   before.old_journal_entry_id IS NOT NULL
                   AND before.old_journal_entry_id
                       IS DISTINCT FROM after.journal_entry_id
               );
            IF mismatch_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: % current transaction semantics or stable Journal pointers changed',
                    mismatch_count;
            END IF;

            WITH current_effect AS (
                SELECT account.id AS account_id,
                       COALESCE(sum(posting.amount_signed), 0) AS amount
                FROM accounts AS account
                LEFT JOIN journal_entries AS journal
                  ON journal.ledger_id = account.ledger_id
                 AND journal.status = 'posted'
                 AND (
                     account.opening_balance_as_of IS NULL
                     OR account.opening_balance_recorded_at IS NOT NULL
                     OR journal.occurred_at > account.opening_balance_as_of
                 )
                LEFT JOIN postings AS posting
                  ON posting.journal_entry_id = journal.id
                 AND posting.account_id = account.id
                GROUP BY account.id
            ), embedded_effect AS (
                SELECT account.id AS account_id,
                       COALESCE(sum(posting.amount_signed), 0) AS amount
                FROM accounts AS account
                LEFT JOIN journal_entries AS journal
                  ON journal.ledger_id = account.ledger_id
                 AND account.opening_balance_as_of IS NOT NULL
                 AND account.opening_balance_recorded_at IS NOT NULL
                 AND journal.occurred_at <= account.opening_balance_as_of
                 AND journal.created_at
                    <= account.opening_balance_recorded_at
                 AND (
                     journal.status = 'posted'
                     OR journal.status_changed_at
                        > account.opening_balance_recorded_at
                 )
                LEFT JOIN postings AS posting
                  ON posting.journal_entry_id = journal.id
                 AND posting.account_id = account.id
                GROUP BY account.id
            ), after_balance AS (
                SELECT account.id AS account_id,
                       account.opening_balance
                           + current_effect.amount
                           - embedded_effect.amount AS balance
                FROM accounts AS account
                JOIN current_effect
                  ON current_effect.account_id = account.id
                JOIN embedded_effect
                  ON embedded_effect.account_id = account.id
            )
            SELECT count(*) INTO mismatch_count
            FROM _vestry_account_balance_before AS before
            FULL JOIN after_balance AS after USING (account_id)
            WHERE before.account_id IS NULL
               OR after.account_id IS NULL
               OR before.balance IS DISTINCT FROM after.balance;
            IF mismatch_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: % account balances changed',
                    mismatch_count;
            END IF;

            SELECT transaction_count
                + (SELECT count(*) FROM _vestry_orphan_journal_roots)
              INTO expected_count
              FROM _vestry_transaction_counts_before;
            SELECT count(*) INTO actual_count FROM transactions;
            IF actual_count <> expected_count THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: aggregate root count changed unexpectedly (% vs %)',
                    actual_count, expected_count;
            END IF;

            SELECT journal_count + journal_less_count
              INTO expected_count
              FROM _vestry_transaction_counts_before;
            SELECT count(*) INTO actual_count FROM journal_entries;
            IF actual_count <> expected_count THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: Journal count changed unexpectedly (% vs %)',
                    actual_count, expected_count;
            END IF;

            SELECT posting_count
                     + journal_less_count
                     + journal_less_transfer_count
              INTO expected_count
              FROM _vestry_transaction_counts_before;
            SELECT count(*) INTO actual_count FROM postings;
            IF actual_count <> expected_count THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: Posting count changed unexpectedly (% vs %)',
                    actual_count, expected_count;
            END IF;

            SELECT transaction_count
              INTO expected_count
              FROM _vestry_transaction_counts_before;
            SELECT count(*) INTO actual_count FROM current_transactions;
            IF actual_count <> expected_count THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: current transaction cardinality changed (% vs %)',
                    actual_count, expected_count;
            END IF;

            SELECT count(*) INTO mismatch_count
            FROM _vestry_orphan_journal_roots AS orphan
            JOIN current_transactions AS current
              ON current.id = orphan.transaction_id;
            IF mismatch_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: voided recovered roots became current';
            END IF;

            SELECT count(*) INTO mismatch_count
            FROM journal_entries AS journal
            JOIN transactions AS transaction
              ON transaction.id = journal.transaction_id
            WHERE journal.ledger_id <> transaction.ledger_id;
            IF mismatch_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: cross-ledger Journal ownership remains';
            END IF;

            SELECT count(*) INTO mismatch_count
            FROM transaction_source_identities
            WHERE provider <> lower(btrim(provider))
               OR btrim(provider) = ''
               OR btrim(external_id) = '';
            IF mismatch_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: non-canonical source identity remains';
            END IF;

            SELECT count(*) INTO mismatch_count
            FROM (
                SELECT owner_user_id
                FROM ledgers
                GROUP BY owner_user_id
                HAVING count(*) > 1
            ) AS duplicate_owner;
            IF mismatch_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: owner ledger singleton invariant is false';
            END IF;
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint AS constraint_row
                JOIN pg_index AS index_row
                  ON index_row.indexrelid = constraint_row.conindid
                WHERE constraint_row.conrelid = 'ledgers'::regclass
                  AND constraint_row.conname =
                      'uq_ledgers_owner_user_id_singleton'
                  AND constraint_row.contype = 'u'
                  AND index_row.indisunique
                  AND index_row.indnullsnotdistinct
            ) OR to_regclass('ix_ledgers_owner_user_id') IS NOT NULL THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: exact owner singleton constraint is missing or redundant';
            END IF;

            IF to_regprocedure(
                'vestry_maintenance_purge_is_authorized()'
            ) IS NULL
               OR to_regprocedure(
                   'vestry_begin_ledger_purge(uuid)'
               ) IS NULL THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: controlled maintenance purge seam is missing';
            END IF;
            IF NOT EXISTS (
                SELECT 1
                FROM pg_proc AS procedure_row
                WHERE procedure_row.oid = to_regprocedure(
                    'vestry_maintenance_purge_is_authorized()'
                )
                  AND procedure_row.prosecdef
                  AND procedure_row.proconfig @> ARRAY[
                      'search_path=pg_catalog, pg_temp'
                  ]
            ) THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: maintenance purge authorizer is not a catalog-pinned SECURITY DEFINER';
            END IF;
            IF NOT EXISTS (
                SELECT 1
                FROM pg_proc AS procedure_row
                WHERE procedure_row.oid = to_regprocedure(
                    'vestry_begin_ledger_purge(uuid)'
                )
                  AND procedure_row.prosecdef
                  AND procedure_row.proconfig @> ARRAY[
                      format(
                          'search_path=pg_catalog, %I, pg_temp',
                          current_schema()
                      )
                  ]
            ) THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: maintenance purge opener is not a search-path-pinned SECURITY DEFINER';
            END IF;
            IF EXISTS (
                SELECT 1
                FROM pg_proc AS procedure_row
                CROSS JOIN LATERAL aclexplode(
                    COALESCE(
                        procedure_row.proacl,
                        acldefault('f', procedure_row.proowner)
                    )
                ) AS privilege_row
                WHERE procedure_row.oid = to_regprocedure(
                    'vestry_begin_ledger_purge(uuid)'
                )
                  AND privilege_row.grantee = 0
                  AND privilege_row.privilege_type = 'EXECUTE'
            ) THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: PUBLIC can open the maintenance purge gate';
            END IF;
            SELECT count(*) INTO mismatch_count
            FROM pg_roles AS runtime_role
            WHERE runtime_role.rolname IN (
                'vestry_app', 'authenticated', 'anon'
            )
              AND has_function_privilege(
                  runtime_role.oid,
                  to_regprocedure('vestry_begin_ledger_purge(uuid)'),
                  'EXECUTE'
              );
            IF mismatch_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: % ordinary runtime roles can open the maintenance purge gate',
                    mismatch_count;
            END IF;
            SELECT count(*) INTO mismatch_count
            FROM pg_roles AS maintenance_role
            WHERE maintenance_role.rolname IN (
                'vestry_migration', 'vestry_ledger_maintenance'
            )
              AND NOT has_function_privilege(
                  maintenance_role.oid,
                  to_regprocedure('vestry_begin_ledger_purge(uuid)'),
                  'EXECUTE'
              );
            IF mismatch_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: % declared maintenance roles cannot open the purge gate',
                    mismatch_count;
            END IF;

            SELECT count(*) INTO mismatch_count
            FROM (
                VALUES
                    (
                        'journal_entries'::regclass,
                        'journal_entries_revision_immutability',
                        31::smallint
                    ),
                    (
                        'transactions'::regclass,
                        'transactions_aggregate_immutability',
                        27::smallint
                    ),
                    (
                        'postings'::regclass,
                        'postings_revision_immutability',
                        27::smallint
                    ),
                    (
                        'fx_execution_contexts'::regclass,
                        'fx_execution_contexts_revision_immutability',
                        27::smallint
                    ),
                    (
                        'transaction_source_identities'::regclass,
                        'transaction_source_identity_immutability',
                        27::smallint
                    )
            ) AS expected(table_id, trigger_name, trigger_type)
            LEFT JOIN pg_trigger AS actual
              ON actual.tgrelid = expected.table_id
             AND actual.tgname = expected.trigger_name
             AND NOT actual.tgisinternal
            WHERE actual.oid IS NULL
               OR actual.tgtype <> expected.trigger_type
               OR actual.tgenabled = 'D';
            IF mismatch_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: % immutable aggregate/revision gates are incomplete',
                    mismatch_count;
            END IF;

            SELECT count(*) INTO mismatch_count
            FROM (
                VALUES
                    (
                        'postings'::regclass,
                        'postings_journal_shape_gate'
                    ),
                    (
                        'transactions'::regclass,
                        'transactions_journal_shape_gate'
                    ),
                    (
                        'journal_entries'::regclass,
                        'journal_entries_shape_gate'
                    ),
                    (
                        'fx_execution_contexts'::regclass,
                        'fx_execution_contexts_shape_gate'
                    ),
                    (
                        'accounts'::regclass,
                        'accounts_journal_shape_gate'
                    ),
                    (
                        'categories'::regclass,
                        'categories_journal_shape_gate'
                    )
            ) AS expected(table_id, trigger_name)
            LEFT JOIN pg_trigger AS actual
              ON actual.tgrelid = expected.table_id
             AND actual.tgname = expected.trigger_name
             AND NOT actual.tgisinternal
            WHERE actual.oid IS NULL
               OR actual.tgtype <> 29
               OR actual.tgconstraint = 0
               OR actual.tgenabled = 'D';
            IF mismatch_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: % deferred topology/currency/leaf shape gates are incomplete',
                    mismatch_count;
            END IF;

            SELECT count(*) INTO mismatch_count
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND (
                  (
                      table_name = 'transactions'
                      AND column_name IN (
                          'account_id', 'counter_account_id', 'category_id',
                          'journal_entry_id', 'amount', 'currency', 'type',
                          'date', 'description', 'tags', 'external_ref',
                          'source_type', 'source_id',
                          'exclude_from_budget', 'exclude_from_ei'
                      )
                  )
                  OR (
                      table_name = 'journal_entries'
                      AND column_name IN ('source_type', 'source_id')
                  )
              );
            IF mismatch_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: legacy financial projection columns remain';
            END IF;

            IF NOT EXISTS (
                SELECT 1
                FROM pg_class
                WHERE oid = 'current_transactions'::regclass
                  AND relkind = 'v'
                  AND reloptions @> ARRAY[
                      'security_invoker=true',
                      'security_barrier=true'
                  ]
            ) THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: current_transactions view security options are incomplete';
            END IF;

            SELECT count(*) INTO mismatch_count
            FROM pg_roles AS runtime_role
            CROSS JOIN (
                VALUES
                    ('ledgers'::regclass),
                    ('transactions'::regclass),
                    ('journal_entries'::regclass),
                    ('postings'::regclass),
                    ('transaction_source_identities'::regclass),
                    ('current_transactions'::regclass)
            ) AS required_read(table_id)
            WHERE runtime_role.rolname IN (
                'vestry_app', 'authenticated', 'anon'
            )
              AND NOT has_table_privilege(
                  runtime_role.oid,
                  required_read.table_id,
                  'SELECT'
              );
            IF mismatch_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: % runtime read grants required by the security-invoker view are missing',
                    mismatch_count;
            END IF;

            SELECT count(*) INTO mismatch_count
            FROM pg_roles AS runtime_role
            WHERE runtime_role.rolname IN ('vestry_app', 'authenticated')
              AND NOT has_table_privilege(
                  runtime_role.oid,
                  'transaction_source_identities'::regclass,
                  'INSERT'
              );
            IF mismatch_count > 0 THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: % runtime source-identity insert grants are missing',
                    mismatch_count;
            END IF;

            IF NOT EXISTS (
                SELECT 1
                FROM pg_class
                WHERE oid = 'transaction_source_identities'::regclass
                  AND relrowsecurity
            ) THEN
                RAISE EXCEPTION
                    'canonical transaction migration rolled back: source identity RLS is disabled';
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    _lock_and_fail_closed_preflight()
    _migrate_automation_capability_snapshots()
    _hard_cut_legacy_proposals_and_approval_snapshots()
    _install_proposal_integrity_gates()
    _capture_old_semantics()
    _backfill_journals_and_roots()
    _create_source_identity_table()
    _replace_schema_and_create_view()
    _install_shape_gate_and_rls()
    _verify_new_semantics()


def downgrade() -> None:
    raise RuntimeError(
        "Canonical transaction aggregates cannot be downgraded without "
        "restoring the verified pre-migration backup"
    )
