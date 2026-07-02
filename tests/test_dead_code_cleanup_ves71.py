from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_dead_frontend_files_are_gone() -> None:
    dead_files = [
        "frontend/src/pages/ChatPage/SourcesStack.tsx",
        "frontend/src/pages/ChatPage/TypewriterText.tsx",
        "frontend/src/pages/ChatPage/MarketIntelligenceStrip.tsx",
        "frontend/src/pages/ChatPage/LeftNavigation.tsx",
        "frontend/src/pages/ChatPage/NavIcon.tsx",
        "frontend/src/pages/ChatPage/constants.ts",
        "frontend/src/components/ui/GlassSurface.jsx",
        "frontend/src/components/ui/GlassSurface.css",
        "frontend/src/components/ui/GlassSurface.d.ts",
    ]

    for relative_path in dead_files:
        assert not (ROOT / relative_path).exists(), f"{relative_path} should be removed"


def test_duplicate_frontend_app_router_is_gone() -> None:
    assert not (ROOT / "frontend/src/app").exists()


def test_legacy_firefly_scripts_are_gone() -> None:
    dead_paths = [
        "scripts/firefly",
        "scripts/check_liabilities.py",
        "scripts/full_financial_scan.py",
        "scripts/fix_mariadb_permissions.sh",
        "scripts/docker_rebuild.sh",
        "scripts/test/quant_agent_test.py",
        "scripts/test/scout_quant.py",
    ]

    for relative_path in dead_paths:
        assert not (ROOT / relative_path).exists(), f"{relative_path} should be removed"


def test_dead_backend_files_are_gone() -> None:
    dead_files = [
        "vestry/orchestrator/graphs/state.py",
        "vestry/agents/guardian/rulesets/risk_rules.yaml",
        "vestry/agents/guardian/rulesets/tax_rules.yaml",
        "vestry/agents/guardian/rulesets/regulatory_rules.yaml",
    ]

    for relative_path in dead_files:
        assert not (ROOT / relative_path).exists(), f"{relative_path} should be removed"


def test_dead_chatpage_symbols_are_gone() -> None:
    utils_source = (ROOT / "frontend/src/pages/ChatPage/utils.tsx").read_text(encoding="utf-8")
    chat_page_source = (ROOT / "frontend/src/pages/ChatPage/ChatPage.tsx").read_text(encoding="utf-8")
    guardian_init_source = (ROOT / "vestry/agents/guardian/__init__.py").read_text(encoding="utf-8")
    guardian_rules_source = (ROOT / "vestry/agents/guardian/rules.py").read_text(encoding="utf-8")
    chat_types_source = (ROOT / "frontend/src/pages/ChatPage/types.ts").read_text(encoding="utf-8")

    assert "export const formatRunway" not in utils_source
    assert "export const formatTextWithHighlights" not in utils_source
    assert "activeAgent" not in chat_page_source
    assert "setActiveAgent" not in chat_page_source
    assert "YAML rulesets" not in guardian_init_source
    assert "risk_rules.yaml" not in guardian_init_source
    assert "tax_rules.yaml" not in guardian_init_source
    assert "regulatory_rules.yaml" not in guardian_init_source
    assert "configured via YAML" not in guardian_rules_source
    assert "used in MarketIntelligenceStrip" not in chat_types_source
    assert "export interface SourceItem" not in chat_types_source
