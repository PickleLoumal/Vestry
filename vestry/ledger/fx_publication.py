"""Record one timestamp per committed FX frontier; readers bind a scalar revision."""

from contextlib import asynccontextmanager
from contextvars import ContextVar

from sqlalchemy import text

_bound_revisions = ContextVar("fx_publication_revisions", default=None)
_PENDING = "fx_publication_ledgers"


def note_pending_ledger(session, ledger_id):
    session.info.setdefault(_PENDING, set()).add(ledger_id)


def take_pending_ledgers(session):
    return sorted(session.info.pop(_PENDING, ()), key=str)


async def advance_publication(session, ledger_id):
    # Acquire the publisher lock in its own statement. READ COMMITTED takes a
    # fresh snapshot for the statements following a wait on a prior publisher.
    await session.execute(
        text(
            "SELECT pg_advisory_xact_lock(hashtextextended("
            "'vestry.fx.publication.' || CAST(:ledger AS text), 0))"
        ),
        {"ledger": str(ledger_id)},
    )
    await session.execute(
        text("""
            WITH visible AS (
                SELECT max(recorded_revision) AS revision
                FROM fx_rates WHERE ledger_id = :ledger
            ), prior AS (
                SELECT through_revision, published_at FROM fx_publications
                WHERE ledger_id = :ledger ORDER BY through_revision DESC LIMIT 1
            )
            INSERT INTO fx_publications (ledger_id, through_revision, published_at)
            SELECT :ledger, visible.revision, GREATEST(
                statement_timestamp(),
                (SELECT published_at + interval '1 microsecond' FROM prior)
            ) FROM visible
            WHERE visible.revision > COALESCE((SELECT through_revision FROM prior), -1)
        """),
        {"ledger": ledger_id},
    )


async def load_revisions(ledger_id, cutoffs):
    from vestry.ledger.db import session_scope

    async with session_scope(independent=True) as session:
        await advance_publication(session, ledger_id)
        rows = await session.execute(
            text("""
            SELECT cutoff, COALESCE((SELECT through_revision FROM fx_publications
                WHERE ledger_id = :ledger AND published_at <= cutoff
                ORDER BY published_at DESC LIMIT 1), -1)
            FROM unnest(CAST(:cutoffs AS timestamptz[])) AS cut(cutoff)
            """),
            {"ledger": ledger_id, "cutoffs": list(cutoffs)},
        )
        return dict(rows.tuples().all())


@asynccontextmanager
async def fx_publication_scope(ledger_id, cutoffs):
    if not cutoffs:
        yield
        return
    revisions = await load_revisions(ledger_id, cutoffs)
    token = _bound_revisions.set((str(ledger_id), revisions))
    try:
        yield
    finally:
        _bound_revisions.reset(token)


async def published_revision(ledger_id, cutoff):
    if cutoff is None:
        return None
    binding = _bound_revisions.get()
    if binding is not None and str(ledger_id) == binding[0] and cutoff in binding[1]:
        return binding[1][cutoff]
    return (await load_revisions(ledger_id, [cutoff]))[cutoff]
