from vestry.ledger.repositories.global_search import _LEDGER_GLOBAL_SEARCH_SQL


def test_global_search_reads_goal_identity_from_current_definition() -> None:
    sql = str(_LEDGER_GLOBAL_SEARCH_SQL)

    assert "JOIN goal_definition_revisions AS definition" in sql
    assert "definition.id = goal.current_definition_revision_id" in sql
    assert "definition.goal_id = goal.id" in sql
    assert "definition.ledger_id = goal.ledger_id" in sql
    assert "definition.title AS title" in sql
    assert "definition.purpose AS subtitle" in sql
    assert "goal.title" not in sql
    assert "goal.scope_value" not in sql
    assert "goal.metadata" not in sql
