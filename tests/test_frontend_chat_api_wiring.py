from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CHAT_PAGE = ROOT / "frontend/src/pages/ChatPage/ChatPage.tsx"
CHAT_SESSION_SIDEBAR = ROOT / "frontend/src/pages/ChatPage/ChatSessionSidebar.tsx"
ENVIRONMENT_CONTEXT = ROOT / "frontend/src/pages/ChatPage/useEnvironmentContext.ts"
MARKET_DATA_HOOK = ROOT / "frontend/src/hooks/useMarketData.ts"
USE_API = ROOT / "frontend/src/hooks/useApi.ts"
FETCHER = ROOT / "frontend/src/shared/api/fetcher.ts"
RUNTIME = ROOT / "frontend/src/shared/api/runtime.ts"
STREAMING = ROOT / "frontend/src/shared/api/streaming.ts"
SUPABASE_CLIENT = ROOT / "frontend/src/lib/supabaseClient.ts"

FORBIDDEN_LITERALS = (
    "http://127.0.0.1:8000",
    "dev-token",
    "vestry-dev-token",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _uses_custom_fetch(source: str) -> bool:
    return "customFetch(" in source or "customFetch<" in source


def test_chat_files_do_not_hardcode_api_url_or_dev_token() -> None:
    for path in (
        CHAT_PAGE,
        CHAT_SESSION_SIDEBAR,
        ENVIRONMENT_CONTEXT,
        MARKET_DATA_HOOK,
        USE_API,
    ):
        source = _read(path)
        for forbidden in FORBIDDEN_LITERALS:
            assert forbidden not in source, f"{path} still contains {forbidden!r}"


def test_chat_page_uses_shared_stream_and_rest_clients() -> None:
    source = _read(CHAT_PAGE)

    assert "useChatPageController" in source
    assert "fetch(" not in source


def test_sidebar_and_context_hooks_use_shared_rest_client() -> None:
    for path in (CHAT_SESSION_SIDEBAR, ENVIRONMENT_CONTEXT, MARKET_DATA_HOOK):
        source = _read(path)
        assert _uses_custom_fetch(source), f"{path} should use customFetch()"
        assert "fetch(" not in source, f"{path} should not use raw fetch()"


def test_shared_api_runtime_is_reused_and_storage_safe() -> None:
    runtime_source = _read(RUNTIME)
    fetcher_source = _read(FETCHER)
    streaming_source = _read(STREAMING)

    assert "function getStorageItem" in runtime_source
    assert "try" in runtime_source and "catch" in runtime_source
    assert "localStorage.getItem" in runtime_source
    assert "vestry-dev-token" not in runtime_source
    assert "getAuthToken" not in runtime_source

    assert "from './runtime'" in fetcher_source
    assert "getApiBaseUrl" in fetcher_source
    assert "getSupabaseAccessToken" in fetcher_source
    assert "new Headers" in fetcher_source
    assert "headers.set('Authorization'" in fetcher_source

    assert "from './runtime'" in streaming_source
    assert "getApiBaseUrl" in streaming_source
    assert "getSupabaseAccessToken" in streaming_source

    assert "getAuthToken" not in fetcher_source
    assert "getAuthToken" not in streaming_source


def test_use_api_uses_shared_runtime_helpers() -> None:
    source = _read(USE_API)

    assert "@/shared/api/runtime" in source
    assert "getApiBaseUrl()" in source
    assert "getSupabaseAccessToken" in source
    assert "credentials: 'include'" not in source
    assert "getAuthToken()" not in source


def test_dev_bearer_fallback_is_scoped_to_missing_supabase_config() -> None:
    source = _read(SUPABASE_CLIENT)

    assert "vestry-dev-token" in source
    assert "import.meta.env.DEV" in source
    assert "if (!supabase)" in source


def test_chat_tool_permission_resolve_uses_supabase_bearer_provider() -> None:
    source = _read(ROOT / "frontend/src/pages/ChatPage/useAgentAnalyzeStream.ts")

    assert "getSupabaseAccessToken" in source
    assert "getAuthToken" not in source
    assert "credentials: 'include'" not in source
