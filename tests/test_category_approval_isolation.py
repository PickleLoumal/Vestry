"""Approval fences must follow budget meaning across template copies."""

from copy import deepcopy

import pytest

from vestry.application.services.category_commands import category_state_revision


@pytest.fixture
def state():
    def budget(category_id=None):
        return {
            "id": f"aug-{category_id or 'total'}",
            "created_at": "2026-08-01T00:00:00Z",
            "period_type": "template",
            "period_value": "2026-08",
            "scope_type": "category" if category_id else "total",
            "scope_ref_id": category_id,
            "category_id": category_id,
            "category_snapshot": {"root_id": category_id} if category_id else None,
            "amount": "100" if category_id else "1000",
            "currency": "HKD",
        }

    return {
        "ledger_id": "ledger",
        "categories": [
            {"id": name, "name": name, "parent_id": None, "type": "expense"}
            for name in ("a", "b", "c")
        ],
        "budgets": [budget(), budget("a"), budget("b"), budget("c")],
    }


def rollover(state, *, month="2026-09", removed="a"):
    # clear_category_allocations preserves the old template and copies the
    # remaining allocations, assigning new storage IDs and creation times.
    state["budgets"] += [
        {
            **row,
            "id": f"{month}-{row['id']}",
            "created_at": f"{month}-24T12:00:00Z",
            "period_value": month,
        }
        for row in state["budgets"]
        if row["period_value"] == "2026-08" and row["category_id"] != removed
    ]


def revision(state, category="b", action="delete"):
    return category_state_revision(state, {"action": action, "category_id": category})


def test_independent_deletions_survive_budget_template_rollover(state):
    before = {category: revision(state, category) for category in ("b", "c")}
    rollover(state)
    state["categories"] = [row for row in state["categories"] if row["id"] != "a"]
    for category in ("b", "c"):
        assert revision(state, category) == before[category]
    state["budgets"] = [
        row
        for row in state["budgets"]
        if not (row["period_value"] == "2026-09" and row["category_id"] == "b")
    ]
    state["categories"] = [row for row in state["categories"] if row["id"] != "b"]
    assert revision(state, "c") == before["c"]


def test_equivalent_storage_rewrite_and_row_order_do_not_invalidate_review(state):
    before = revision(state)
    for row in state["budgets"]:
        row["id"] = f"new-{row['id']}"
        row["created_at"] = "2026-09-24T00:00:00Z"
    state["budgets"].reverse()
    assert revision(state) == before


@pytest.mark.parametrize("field,value", [("amount", "250"), ("currency", "USD")])
@pytest.mark.parametrize("scope", ["category", "total"])
def test_review_rejects_changed_budget_value(state, scope, field, value):
    before = revision(state)
    next(
        row
        for row in state["budgets"]
        if row["scope_type"] == scope and row["category_id"] in (None, "b")
    )[field] = value
    assert revision(state) != before


def test_review_rejects_allocation_disappearing_at_a_new_template_boundary(state):
    before = revision(state)
    rollover(state, removed="b")
    assert revision(state) != before


def test_review_rejects_future_effective_date_change(state):
    rollover(state, month="2026-11", removed="b")
    before = revision(state)
    for row in state["budgets"]:
        if row["period_value"] == "2026-11":
            row["period_value"] = "2026-12"
    assert revision(state) != before


def test_review_rejects_future_allocation_change_and_return_to_old_value(state):
    before = revision(state)
    rollover(state, month="2026-11")
    rollover(state, month="2026-12")
    next(
        row
        for row in state["budgets"]
        if row["category_id"] == "b" and row["period_value"] == "2026-11"
    )["amount"] = "250"
    assert revision(state) != before


@pytest.mark.parametrize("change", ["add", "remove", "move", "amount"])
def test_review_rejects_monthly_override_change(state, change):
    override = {
        **state["budgets"][2],
        "period_type": "month",
        "period_value": "2026-10",
        "id": "oct-b",
    }
    if change != "add":
        state["budgets"].append(override)
    before = revision(state)
    if change == "add":
        state["budgets"].append(override)
    elif change == "remove":
        state["budgets"].remove(override)
    elif change == "move":
        override["period_value"] = "2026-11"
    else:
        override["amount"] = "250"
    assert revision(state) != before


@pytest.mark.parametrize("target", ["category", "parent", "ledger"])
def test_category_and_ownership_changes_remain_fenced(state, target):
    state["categories"][1]["parent_id"] = "c"
    before = revision(state)
    if target == "ledger":
        state["ledger_id"] = "other-ledger"
    else:
        state["categories"][1 if target == "category" else 2]["name"] = "changed"
    assert revision(state) != before


def test_shared_parent_budget_reset_still_requires_new_review(state):
    state["categories"][1]["parent_id"] = "c"
    before = revision(state)
    rollover(state, removed="c")
    assert revision(state) != before


def test_unrelated_budgets_and_transaction_stats_do_not_invalidate_review(state):
    before = revision(state)
    state["budgets"][1]["amount"] = "500"
    state["categories"][1]["transaction_count"] = 7
    state["categories"][1]["last_applied_at"] = "2026-09-24"
    assert revision(state) == before


def test_nonstructural_edit_does_not_depend_on_budgets(state):
    before = category_state_revision(
        state, {"action": "update", "category_id": "b", "name": "new"}
    )
    changed = deepcopy(state)
    changed["budgets"] = []
    assert (
        category_state_revision(
            changed, {"action": "update", "category_id": "b", "name": "new"}
        )
        == before
    )


def test_sibling_creation_does_not_invalidate_review_but_parent_edit_does(state):
    parent = state["categories"][0]
    parent["is_leaf"] = True
    change = {"action": "create", "name": "new child", "parent_id": parent["id"]}
    before = category_state_revision(state, change)
    parent["is_leaf"] = False
    state["categories"].append(
        {
            "id": "sibling",
            "name": "sibling",
            "parent_id": parent["id"],
            "type": "expense",
        }
    )
    assert category_state_revision(state, change) == before
    parent["name"] = "Renamed parent"
    assert category_state_revision(state, change) != before
