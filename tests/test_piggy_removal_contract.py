from __future__ import annotations

from pathlib import Path

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER

ROOT = Path(__file__).resolve().parents[1]


def test_main_app_and_cli_do_not_expose_legacy_piggy_entry_points() -> None:
    app_source = (ROOT / "vestry/presentation/app.py").read_text(encoding="utf-8")
    cli_source = (ROOT / "vestry/cli/main.py").read_text(encoding="utf-8")

    assert "piggy_banks" not in app_source
    assert '"/piggy-banks"' not in app_source
    assert "piggy_banks" not in cli_source
    assert 'name="piggy"' not in cli_source


def test_secondary_clients_do_not_expose_legacy_piggy_entry_points() -> None:
    package_cli_entry = (ROOT / "packages/cli/src/index.tsx").read_text(
        encoding="utf-8"
    )
    shared_openapi_schema = (
        ROOT / "packages/runtime-contracts/src/openapi.ts"
    ).read_text(encoding="utf-8")
    package_cli_dist = (ROOT / "packages/cli/dist/vestry.js").read_text(
        encoding="utf-8"
    )
    package_cli_map = (ROOT / "packages/cli/dist/vestry.js.map").read_text(
        encoding="utf-8"
    )
    ios_more = (ROOT / "ios/Vestry/Navigation/MoreView.swift").read_text(
        encoding="utf-8"
    )
    vite_config = (ROOT / "frontend/vite.config.ts").read_text(encoding="utf-8")

    assert not (ROOT / "packages/cli/src/commands/piggy.ts").exists()
    assert "registerPiggyCommands" not in package_cli_entry
    assert "/piggy-banks" not in shared_openapi_schema
    assert "linked_piggy_bank_id" not in shared_openapi_schema
    assert "PiggyBank" not in shared_openapi_schema
    assert "registerPiggyCommands" not in package_cli_dist
    assert "/piggy-banks" not in package_cli_dist
    assert "registerPiggyCommands" not in package_cli_map
    assert "/piggy-banks" not in package_cli_map
    assert "Piggy Banks" not in ios_more
    assert "'/piggy-banks'" not in vite_config


def test_ios_does_not_ship_legacy_piggy_feature_files() -> None:
    legacy_paths = (
        ROOT / "ios/Vestry/Features/PiggyBanks/PiggyBanksView.swift",
        ROOT / "ios/Vestry/Models/PiggyBank.swift",
        ROOT / "ios/Vestry/Services/PiggyBankService.swift",
    )

    assert all(not path.exists() for path in legacy_paths)


def test_ledger_proposal_registry_does_not_expose_legacy_savings_transfer() -> None:
    from vestry.agents.ledger.tools import (
        create_default_proposal_service,
        create_ledger_proposal_tools,
    )

    service = create_default_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    tools, handlers = create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    assert "propose_savings_transfer" not in {tool["name"] for tool in tools}
    assert "propose_savings_transfer" not in handlers
    assert "savings_transfer" not in service._executors
