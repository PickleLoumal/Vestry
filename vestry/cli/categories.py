"""
Category CLI commands.
"""

from __future__ import annotations

import typer

from vestry.cli._runner import echo_json, fail, require_confirmation, run
from vestry.ledger.repositories.category import LedgerCategoryRepository

app = typer.Typer(help="Manage categories.")


def _repo(ledger_id: str | None) -> LedgerCategoryRepository:
    return LedgerCategoryRepository(ledger_id=ledger_id)


@app.command("list")
def list_categories(
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
) -> None:
    """List categories."""
    try:
        echo_json(run(_repo(ledger_id).list_categories()))
    except Exception as exc:
        fail("Failed to list categories.", details=str(exc))


@app.command("create")
def create_category(
    name: str = typer.Option(..., "--name", help="Category name."),
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
    category_type: str = typer.Option(
        "expense", "--type", help="Category type: expense or income."
    ),
    parent_id: str | None = typer.Option(
        None, "--parent-id", help="Optional parent category ID."
    ),
    notes: str | None = typer.Option(None, "--notes", help="Optional notes."),
) -> None:
    """Create a category."""
    normalized_type = category_type.lower().strip()
    if normalized_type not in {"expense", "income"}:
        fail("Category type must be one of: expense, income.")

    try:
        created = run(
            _repo(ledger_id).create(
                name=name,
                category_type=normalized_type,
                parent_id=parent_id,
                notes=notes,
            )
        )
        echo_json(created)
    except ValueError as exc:
        fail("Invalid category payload.", details=str(exc))
    except Exception as exc:
        fail("Failed to create category.", details=str(exc))


@app.command("get")
def get_category(
    category_id: str = typer.Argument(..., help="Category ID."),
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
) -> None:
    """Get one category by ID."""
    try:
        category = run(_repo(ledger_id).get_by_id(category_id))
        if category is None:
            fail("Category not found.")
        echo_json(category)
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to fetch category.", details=str(exc))


@app.command("update")
def update_category(
    category_id: str = typer.Argument(..., help="Category ID."),
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
    name: str | None = typer.Option(None, "--name", help="New category name."),
    category_type: str | None = typer.Option(
        None, "--type", help="New category type: expense or income."
    ),
    parent_id: str | None = typer.Option(
        None, "--parent-id", help="New parent category ID."
    ),
    notes: str | None = typer.Option(None, "--notes", help="New notes."),
) -> None:
    """Update category fields."""
    if (
        name is None
        and category_type is None
        and parent_id is None
        and notes is None
    ):
        fail("No update fields provided.")

    normalized_type: str | None = None
    if category_type is not None:
        normalized_type = category_type.lower().strip()
        if normalized_type not in {"expense", "income"}:
            fail("Category type must be one of: expense, income.")

    try:
        updated = run(
            _repo(ledger_id).update(
                category_id=category_id,
                name=name,
                parent_id=parent_id,
                notes=notes,
                category_type=normalized_type,
                patch_parent_id=parent_id is not None,
                patch_notes=notes is not None,
            )
        )
        if updated is None:
            fail("Category not found.")
        echo_json(updated)
    except typer.Exit:
        raise
    except ValueError as exc:
        fail("Invalid category update.", details=str(exc))
    except Exception as exc:
        fail("Failed to update category.", details=str(exc))


@app.command("delete")
def delete_category(
    category_id: str = typer.Argument(..., help="Category ID."),
    ledger_id: str | None = typer.Option(None, "--ledger-id", help="Optional ledger ID."),
    yes: bool = typer.Option(
        False, "--yes", help="Skip confirmation prompt for delete."
    ),
) -> None:
    """Delete a category."""
    require_confirmation(yes=yes, action=f"Delete category {category_id}")

    try:
        deleted = run(_repo(ledger_id).delete(category_id))
        if not deleted:
            fail("Category not found.")
        echo_json({"success": True, "message": "Category deleted."})
    except typer.Exit:
        raise
    except Exception as exc:
        fail("Failed to delete category.", details=str(exc))
