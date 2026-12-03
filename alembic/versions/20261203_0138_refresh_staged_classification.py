"""Refresh open expense reviews and retire obsolete leaf-only CSV rejections."""

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from alembic import op

revision = "20261203_0138"
down_revision = "20261201_0137"
branch_labels = None
depends_on = None


def _retired(issue):
    if not isinstance(issue, dict):
        return False
    if issue.get("code") == "source_parent_category_requires_leaf":
        return True
    if issue.get("code") != "ledger_rejected":
        return False
    message = " ".join(str(issue.get("message") or "").casefold().split())
    return (
        issue.get("reason_code") == "category_not_leaf"
        or "transactions must be assigned to a leaf category" in message
        or "choose a leaf category" in message
    )


def upgrade() -> None:
    from vestry.imports.models import CsvImportRowModel as Row
    from vestry.imports.models import CsvImportSessionModel as Import
    from vestry.imports.row_readiness import row_readiness_complete
    from vestry.imports.store import _row_to_domain, _set_session_to_review_count
    from vestry.ledger.tag_query import CANONICAL_LEDGER_TAGS

    candidates = select(Row.session_id).where(
        or_(
            Row.issues.contains([{"code": "source_parent_category_requires_leaf"}]),
            Row.issues.contains([{"code": "ledger_rejected"}]),
            and_(
                Row.transaction_id.is_(None),
                Row.review_complete.is_(True),
                Row.normalized_data.contains({"transaction_type": "expense"}),
                Row.decision != "exclude",
                ~or_(
                    *(
                        Row.normalized_data.contains({"tags": [tag]})
                        for tag in CANONICAL_LEDGER_TAGS
                    )
                ),
            ),
        )
    )
    with Session(bind=op.get_bind()) as db:
        for draft in db.scalars(select(Import).where(Import.id.in_(candidates))):
            rows = db.scalars(select(Row).where(Row.session_id == draft.id)).all()
            changed = False
            for row in rows:
                issues = [issue for issue in row.issues if not _retired(issue)]
                if issues != row.issues:
                    row.issues = issues
                    changed = True
                if row.transaction_id is None and row.decision != "exclude":
                    ready = row_readiness_complete(
                        _row_to_domain(row), account_matches=draft.account_matches
                    )
                    if ready != row.review_complete:
                        row.review_complete = ready
                        changed = True
            if changed and draft.status in {"ready", "needs_input"}:
                _set_session_to_review_count(draft, rows)
                draft.version += 1
            db.flush()


def downgrade() -> None:
    # Historical validation failures cannot be reconstructed after reclassification.
    pass
