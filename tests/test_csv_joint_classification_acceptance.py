from dataclasses import replace

from tests.test_csv_review_resolution_store import (
    OWNER,
    _action_item,
    _row,
    _seed_store,
    _terminal_run,
)
from vestry.imports.review_actions import (
    CategoryReference,
    ClassifyRowAction,
    ReviewScope,
)


async def test_accept_joint_type_and_category_preserves_the_confirmed_account():
    row = _row(1)
    row = replace(
        row,
        normalized_data={
            **row.normalized_data,
            "transaction_type": "unknown",
            "category": None,
        },
    )
    store, session = await _seed_store(row)
    (row,) = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={row.id},
    )
    _, items = await _terminal_run(
        store,
        session,
        selected_rows=(row,),
        item_factory=lambda run: (
            _action_item(
                run=run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(row.id,), target_id=None),
                basis_rows=(row,),
                capability_id="type_semantic",
                action=ClassifyRowAction(
                    kind="classify_row",
                    transaction_type="income",
                    category=CategoryReference(
                        reference_kind="existing_category",
                        id="investment-income",
                        name="Investment income",
                        path=("Income", "Investment income"),
                        transaction_type="income",
                    ),
                ),
            ),
        ),
    )
    _, _, accepted = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=items[0].id,
        owner_user_id=OWNER,
        version=session.version,
    )
    assert accepted
    (current,) = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={row.id},
    )
    assert current.normalized_data["transaction_type"] == "income"
    assert current.normalized_data["category"]["id"] == "investment-income"
    assert current.normalized_data["account"] == row.normalized_data["account"]


async def test_basis_compares_money_values_without_rounding_or_format_drift():
    from decimal import Decimal

    from vestry.imports.review_action_engine import (
        build_review_basis,
        review_basis_is_current,
    )

    row = _row(1)
    row = replace(
        row, normalized_data={**row.normalized_data, "settled_amount": "200.00"}
    )
    arguments = {
        "session_version": 1,
        "mapping": {},
        "account_matches": (),
        "category_matches": (),
    }
    basis = build_review_basis(rows=(row,), **arguments)
    for value in ("200.0", Decimal("200.000"), 200):
        current = replace(
            row, normalized_data={**row.normalized_data, "settled_amount": value}
        )
        assert review_basis_is_current(basis, rows=(current,), **arguments)
    changed = replace(
        row,
        normalized_data={
            **row.normalized_data,
            "settled_amount": "200.000000000000000000000000001",
        },
    )
    assert not review_basis_is_current(basis, rows=(changed,), **arguments)
