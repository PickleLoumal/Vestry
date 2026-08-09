from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGACY_ANALYZE_SSE = "/agents/" + "analyze/sse"
LEGACY_AGENTS_APPROVE = "/agents/" + "approve"
LEGACY_TRANSACTIONS_RAW = "/transactions/" + "raw"


def _read(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def test_legacy_analyze_sse_endpoint_is_not_referenced_by_live_clients() -> None:
    live_paths = [
        "frontend/src/App.tsx",
        "frontend/src/pages/index.ts",
        "frontend/src/shared/api/index.ts",
        "frontend/src/shared/api/streaming.ts",
        "packages/cli/src/index.tsx",
        "ios/Vestry/Services/AgentService.swift",
    ]

    for relative_path in live_paths:
        assert LEGACY_ANALYZE_SSE not in _read(relative_path), relative_path


def test_legacy_analyze_sse_endpoint_is_not_in_openapi_or_generated_clients() -> None:
    generated_paths = [
        "frontend/src/shared/api/openapi.json",
        "frontend/src/shared/api/schema.ts",
        "packages/cli/src/api/schema.ts",
    ]

    for relative_path in generated_paths:
        assert LEGACY_ANALYZE_SSE not in _read(relative_path), relative_path


def test_runtime_inspector_page_is_removed() -> None:
    assert not (ROOT / "frontend/src/pages/RuntimeInspectorPage").exists()


def test_legacy_agents_approve_http_contract_is_removed() -> None:
    schema_source = _read("vestry/presentation/schemas/agents.py")
    ws_schema_source = _read("vestry/presentation/schemas/ws.py")
    router_source = _read("vestry/presentation/routers/agents.py")
    proposal_models_source = _read("vestry/application/services/proposal_models.py")
    proposal_service_source = _read("vestry/application/services/proposals.py")
    proposal_store_source = _read(
        "vestry/application/services/proposals_store.py"
    )

    assert "ProposalDecisionRequest" not in schema_source
    assert "ProposalDecisionResponse" not in schema_source
    assert "class ProposalResponse" not in schema_source
    assert "_proposal_response" not in router_source
    assert "include_legacy_single_proposal" not in proposal_models_source
    assert 'out["proposal"]' not in proposal_models_source
    assert "Proposal" + "DecisionOpModel" not in ws_schema_source
    assert "legacy_" + "proposal_id" not in proposal_models_source
    assert "create_" + "proposal(" not in proposal_service_source
    assert "get_alias_" + "target" not in proposal_store_source


def test_legacy_agents_approve_endpoint_is_not_in_openapi_or_generated_clients() -> None:
    generated_paths = [
        "frontend/src/shared/api/openapi.json",
        "frontend/src/shared/api/schema.ts",
        "packages/cli/src/api/schema.ts",
    ]

    for relative_path in generated_paths:
        assert LEGACY_AGENTS_APPROVE not in _read(relative_path), relative_path


def test_legacy_agents_approve_endpoint_is_not_documented_as_live_contract() -> None:
    checked_paths = [
        "AGENTS.md",
        "vestry/presentation/schemas/ws.py",
        "vestry/application/services/proposal_models.py",
        "vestry/ledger/models.py",
    ]

    for relative_path in checked_paths:
        assert LEGACY_AGENTS_APPROVE not in _read(relative_path), relative_path


def test_legacy_transactions_raw_endpoint_is_removed() -> None:
    live_paths = [
        "vestry/presentation/routers/transactions.py",
        "vestry/ledger/repositories/transaction.py",
        "frontend/src/shared/api/client.ts",
        "frontend/src/shared/api/hooks.ts",
        "frontend/src/shared/api/index.ts",
    ]
    generated_paths = [
        "frontend/src/shared/api/openapi.json",
        "frontend/src/shared/api/schema.ts",
        "packages/cli/src/api/schema.ts",
    ]

    for relative_path in live_paths:
        source = _read(relative_path)
        assert LEGACY_TRANSACTIONS_RAW not in source, relative_path
        assert "TransactionsRaw" not in source, relative_path
        assert "get_raw_page" not in source, relative_path
        assert "useTransactionsRaw" not in source, relative_path

    for relative_path in generated_paths:
        assert LEGACY_TRANSACTIONS_RAW not in _read(relative_path), relative_path


def test_charlie_rag_loader_is_removed_in_favor_of_runtime_skill() -> None:
    loaders_init_source = _read("vestry/infrastructure/rag/loaders/__init__.py")
    orchestrator_init_source = _read("vestry/orchestrator/__init__.py")

    assert not (ROOT / "vestry/infrastructure/rag/loaders/charlie_loader.py").exists()
    assert not (ROOT / "scripts/load_charlie_knowledge.py").exists()
    assert not (ROOT / "vestry/orchestrator/agent.py").exists()
    assert (ROOT / "vestry/runtime/skills/library/pf-cfo-advisor/SKILL.md").exists()
    assert "charlie_loader" not in loaders_init_source
    assert "load_charlie_knowledge" not in loaders_init_source
    assert "build_charlie_entries" not in loaders_init_source
    assert "vestry.orchestrator.agent" not in orchestrator_init_source
    assert '"Orchestrator"' not in orchestrator_init_source


def test_cli_headless_prompt_entry_is_removed() -> None:
    cli_entry_source = _read("packages/cli/src/index.tsx")

    assert not (ROOT / "packages/cli/src/headless.ts").exists()
    assert 'option("p"' not in cli_entry_source
    assert "runHeadless" not in cli_entry_source
    assert "headless mode" not in cli_entry_source


def test_ios_chat_tab_is_removed_until_websocket_runtime_exists() -> None:
    tab_source = _read("ios/Vestry/Navigation/AppTabView.swift")

    assert "ChatView()" not in tab_source
    assert "AI Chat" not in tab_source
    assert "bubble.left" not in tab_source


def test_ios_ledger_and_transaction_services_use_current_api_contracts() -> None:
    ledger_service = _read("ios/Vestry/Services/LedgerService.swift")
    ledger_model = _read("ios/Vestry/Models/Ledger.swift")
    transaction_service = _read("ios/Vestry/Services/TransactionService.swift")
    transaction_model = _read("ios/Vestry/Models/Transaction.swift")

    assert "LedgerListResponse" in ledger_service
    assert "let response: [LedgerResponse]" not in ledger_service
    assert "items: [LedgerResponse]" in ledger_model
    assert "baseCurrency" not in ledger_model
    assert "/ledgers/\\(ledgerId)/transactions" not in transaction_service
    assert "/transactions/list" in transaction_service
    assert "limit=\\(size)" in transaction_service
    assert "transactions: [TransactionResponse]" in transaction_model
