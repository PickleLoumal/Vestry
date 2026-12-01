"""Bind ledger identity, currency and snapshot once for financial reads."""

from contextlib import asynccontextmanager

from sqlalchemy import select

from vestry.ledger.currencies import normalize_currency_code
from vestry.ledger.db import ledger_read_snapshot_scope, session_scope
from vestry.ledger.fx_publication import fx_publication_scope
from vestry.ledger.models import LedgerModel, LedgerMutationFrontierModel
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.tenancy import (
    ResolvedLedger,
    get_ledger_owner_user_id,
    resolved_ledger_scope,
)
from vestry.query_session import read_source, read_version_scope
from vestry.vql.sources import DatabaseReader


@asynccontextmanager
async def ledger_read_context(reads=()):
    owner = get_ledger_owner_user_id()

    async def load():
        repository = LedgerRepositoryBase(owner_user_id=owner)
        async with session_scope() as session:
            ledger = await repository._find_existing_ledger(session)
            if ledger is None:
                ledger_id = await repository._resolve_ledger_id(session)
                ledger = await session.get(LedgerModel, ledger_id)
            return ledger.id

    ledger_id, _ = await read_source(("ledger_identity", owner), load)
    cutoffs = {
        r.parameters.known_at
        for r in reads
        if getattr(r.parameters, "known_at", None) is not None
        and (
            r.relation.producer == "ledger.fx"
            or any(f.startswith("reporting_amount.") for f in r.fields)
        )
    }
    async with (
        fx_publication_scope(ledger_id, cutoffs),
        ledger_read_snapshot_scope(
            reuse_existing=True,
            readonly=all(
                read.effect != "projection"
                or (
                    isinstance(read.relation.execute, DatabaseReader)
                    and read.relation.execute.source_kind(read.parameters, read.fields)
                    == "relation"
                )
                for read in reads
            ),
        ) as session,
    ):
        currency, revision = (
            await session.execute(
                select(
                    LedgerModel.reporting_currency, LedgerMutationFrontierModel.revision
                )
                .join(
                    LedgerMutationFrontierModel,
                    LedgerMutationFrontierModel.ledger_id == LedgerModel.id,
                )
                .where(LedgerModel.id == ledger_id, LedgerModel.owner_user_id == owner)
            )
        ).one()
        ledger = ResolvedLedger(
            owner_user_id=owner,
            ledger_id=ledger_id,
            reporting_currency=normalize_currency_code(currency),
        )
        with resolved_ledger_scope(ledger), read_version_scope((ledger_id, revision)):
            yield
