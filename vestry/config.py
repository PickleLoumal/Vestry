"""
Centralized Configuration for Vestry.

Uses pydantic-settings for robust environment variable handling:
- Automatic .env file loading
- Type validation at startup
- Default value fallbacks
- Nested model support
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from vestry.memories.config import MemoryConfig

# Repo root (parent of `vestry/`). Keeps env_file loading valid even when the
# current working directory is outside the project root.
_REPO_ROOT = Path(__file__).resolve().parent.parent
QWEN_CONTEXT_WINDOW_MIN = 8_192
QWEN_CONTEXT_WINDOW_MAX = 2_000_000


def _settings_env_files() -> tuple[Path, ...]:
    return (
        _REPO_ROOT / "config" / ".env.local",
        _REPO_ROOT / "config" / ".env",
        _REPO_ROOT / ".env",
    )


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables.

    Priority (highest to lowest):
    1. Environment variables
    2. .env file (config/.env.local or config/.env)
    3. Default values

    Usage:
        from vestry.config import settings
        api_key = settings.grok_api_key
    """

    model_config = SettingsConfigDict(
        # Absolute paths so uvicorn/tests work regardless of process cwd
        env_file=_settings_env_files(),
        env_file_encoding="utf-8",
        # Case-insensitive environment variable matching
        case_sensitive=False,
        # Extra fields from env are ignored (not errors)
        extra="ignore",
    )

    runtime_mode: Literal["server", "local_app", "public_site"] = Field(
        default="server",
        validation_alias=AliasChoices(
            "runtime_mode",
            "VESTRY_RUNTIME_MODE",
        ),
        description=(
            "Runtime deployment mode. local_app keeps product data on the "
            "user's machine and treats Supabase as auth-only. public_site "
            "serves Railway-hosted public pages without product data APIs."
        ),
    )
    inference_mode: Literal["managed", "direct"] = Field(
        default="managed", validation_alias="VESTRY_INFERENCE_MODE"
    )
    inference_gateway_url: str | None = Field(
        default=None, validation_alias="VESTRY_INFERENCE_GATEWAY_URL"
    )
    prompt_source: Literal["bundled", "langfuse", "proxy"] = Field(
        default="bundled", validation_alias="VESTRY_PROMPT_SOURCE"
    )
    prompt_label: str = Field(
        default="production", validation_alias="VESTRY_PROMPT_LABEL"
    )
    prompt_bundle_url: str | None = Field(
        default=None, validation_alias="VESTRY_PROMPT_BUNDLE_URL"
    )
    prompt_cache_dir: Path | None = Field(
        default=None, validation_alias="VESTRY_PROMPT_CACHE_DIR"
    )
    prompt_refresh_seconds: int = Field(
        default=60, ge=5, le=3600, validation_alias="VESTRY_PROMPT_REFRESH_SECONDS"
    )
    langfuse_host: str = Field(
        default="https://cloud.langfuse.com",
        validation_alias=AliasChoices("LANGFUSE_BASE_URL", "LANGFUSE_HOST"),
    )
    langfuse_public_key: str | None = Field(
        default=None, validation_alias="LANGFUSE_PUBLIC_KEY"
    )
    langfuse_secret_key: SecretStr | None = Field(
        default=None, validation_alias="LANGFUSE_SECRET_KEY", repr=False
    )
    admin_destructive_reset_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "admin_destructive_reset_enabled",
            "VESTRY_ADMIN_DESTRUCTIVE_RESET_ENABLED",
        ),
        description=(
            "Explicit emergency switch for the tenant-scoped destructive ledger "
            "reset endpoint. It is disabled in every runtime mode by default."
        ),
    )
    financial_missions_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "financial_missions_enabled", "VESTRY_FINANCIAL_MISSIONS_ENABLED"
        ),
        description=(
            "Enable Financial Mission routing, tools and background processing."
        ),
    )

    # WeatherKit credentials belong on the trusted server, never in app bundles.
    weather_provider: Literal["open_meteo", "weatherkit"] = "open_meteo"
    weatherkit_team_id: str = ""
    weatherkit_key_id: str = ""
    weatherkit_service_id: str = ""
    weatherkit_private_key_path: str = ""

    # =====================================================
    # LLM Provider Configuration
    # =====================================================

    provider_credential_encryption_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "provider_credential_encryption_key",
            "VESTRY_PROVIDER_CREDENTIAL_KEY",
        ),
        description=(
            "Base64-encoded 32-byte AES key used to encrypt per-user provider "
            "credentials at rest. Required by the credential management API."
        ),
    )

    chatgpt_credential_encryption_key: str | None = Field(
        default=None,
        repr=False,
        validation_alias=AliasChoices(
            "chatgpt_credential_encryption_key", "VESTRY_CHATGPT_CREDENTIAL_KEY"
        ),
        description=(
            "OS-protected ChatGPT wrapping key supplied by the desktop main process"
        ),
    )

    gmail_credential_encryption_key: str | None = Field(
        default=None, repr=False,
        validation_alias=AliasChoices("gmail_credential_encryption_key", "VESTRY_GMAIL_CREDENTIAL_KEY"),
    )
    gmail_oauth_client_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("gmail_oauth_client_id", "VESTRY_GMAIL_OAUTH_CLIENT_ID"),
    )
    gmail_oauth_client_secret: str | None = Field(
        default=None, repr=False,
        validation_alias=AliasChoices("gmail_oauth_client_secret", "VESTRY_GMAIL_OAUTH_CLIENT_SECRET"),
    )

    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-6.1-sol"
    openai_request_timeout: int = Field(default=300, ge=10, le=1800)

    llm_provider: Literal[
        "xai", "gemini", "glm", "deepseek", "qwen", "openai", "chatgpt"
    ] = Field(
        default="glm",
        validation_alias=AliasChoices("llm_provider", "LLM_PROVIDER"),
        description=(
            "LLM provider: xAI/Grok, Google Gemini, GLM/ZhipuAI, DeepSeek, or Qwen."
        ),
    )

    # =====================================================
    # LLM Configuration (Grok / x.ai)
    # =====================================================

    grok_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "grok_api_key", "GROK_API_KEY", "grok_llm_api_key", "GROK_LLM_API_KEY"
        ),
        description="Grok (xAI) API key",
    )
    grok_base_url: str = Field(
        default="https://api.x.ai/v1",
        validation_alias=AliasChoices(
            "grok_base_url", "GROK_BASE_URL", "grok_llm_base_url", "GROK_LLM_BASE_URL"
        ),
        description="Grok API base URL",
    )
    grok_model: str = Field(
        default="grok-4.3-latest",
        validation_alias=AliasChoices(
            "grok_model", "GROK_MODEL", "grok_llm_model", "GROK_LLM_MODEL"
        ),
        description="Grok model name",
    )

    # =====================================================
    # Google Gemini Configuration
    # =====================================================

    gemini_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "gemini_api_key", "GEMINI_API_KEY", "GOOGLE_AI_API_KEY"
        ),
        description="Google Gemini API key",
    )
    gemini_model: str = Field(
        default="gemini-3.5-flash",
        validation_alias=AliasChoices("gemini_model", "GEMINI_MODEL"),
        description=(
            "Gemini model name (e.g., gemini-3.5-flash, "
            "gemini-3-flash-preview, gemini-2.0-flash)"
        ),
    )
    gemini_base_url: str | None = Field(
        default=None,
        description=(
            "Native Gemini/Vertex REST prefix, e.g. "
            "https://{region}-aiplatform.googleapis.com/v1beta1/projects/PROJECT/locations/REGION"
        ),
    )

    # =====================================================
    # DeepSeek (native, stateless OpenAI Responses API)
    # =====================================================

    deepseek_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("deepseek_api_key", "DEEPSEEK_API_KEY"),
        description="DeepSeek API key (https://api.deepseek.com)",
    )
    deepseek_base_url: str = Field(
        default="https://api.deepseek.com",
        validation_alias=AliasChoices("deepseek_base_url", "DEEPSEEK_BASE_URL"),
        description="DeepSeek native Responses API base URL",
    )
    deepseek_provider_account_id: str = Field(
        default="deepseek-platform-default",
        validation_alias=AliasChoices(
            "deepseek_provider_account_id",
            "DEEPSEEK_PROVIDER_ACCOUNT_ID",
        ),
        description="Stable account identity used for DeepSeek usage telemetry.",
    )
    deepseek_provider_billing_timezone: str = Field(
        default="UTC",
        validation_alias=AliasChoices(
            "deepseek_provider_billing_timezone",
            "DEEPSEEK_PROVIDER_BILLING_TIMEZONE",
        ),
        description="IANA billing timezone used by the DeepSeek provider account.",
    )
    deepseek_model: str = Field(
        default="deepseek-flash",
        validation_alias=AliasChoices("deepseek_model", "DEEPSEEK_MODEL"),
        description="Default DeepSeek V4.1 Flash multimodal model",
    )
    deepseek_reasoning_model: str = Field(
        default="deepseek-v4-pro",
        validation_alias=AliasChoices(
            "deepseek_reasoning_model", "DEEPSEEK_REASONING_MODEL"
        ),
        description="DeepSeek V4 Pro model (thinking and tool calling supported)",
    )
    deepseek_thinking_max_output_tokens: int = Field(
        default=32_768,
        ge=4_096,
        le=384_000,
        validation_alias=AliasChoices(
            "deepseek_thinking_max_output_tokens",
            "DEEPSEEK_THINKING_MAX_OUTPUT_TOKENS",
        ),
        description="Output budget for DeepSeek V4 turns with thinking enabled.",
    )

    # =====================================================
    # Qwen (private OpenAI-compatible Chat Completions deployment)
    # =====================================================

    typesafe_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("typesafe_api_key", "TYPESAFE_API_KEY"),
        description="TypeSafe System One API key for unbound local tooling",
    )

    qwen_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("qwen_api_key", "QWEN_API_KEY"),
        description="Qwen private deployment API key.",
    )
    qwen_base_url: str = Field(
        default="https://36.134.172.6:5443/v1",
        validation_alias=AliasChoices("qwen_base_url", "QWEN_BASE_URL"),
        description="Qwen OpenAI-compatible API base URL.",
    )
    qwen_model: str = Field(
        default="Qwen3.6-27B",
        validation_alias=AliasChoices("qwen_model", "QWEN_MODEL"),
        description="Default Qwen3.6 model id exposed by the private deployment.",
    )
    qwen_verify_ssl: bool = Field(
        default=True,
        validation_alias=AliasChoices("qwen_verify_ssl", "QWEN_VERIFY_SSL"),
        description=(
            "Verify the Qwen endpoint's TLS certificate. Keep enabled in "
            "production; disable only as an explicit temporary diagnostic."
        ),
    )
    qwen_tls_ca_bundle: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "qwen_tls_ca_bundle",
            "QWEN_TLS_CA_BUNDLE",
        ),
        description="Optional private CA bundle used to verify the Qwen endpoint.",
    )
    qwen_context_window_override: int | None = Field(
        default=None,
        ge=QWEN_CONTEXT_WINDOW_MIN,
        le=QWEN_CONTEXT_WINDOW_MAX,
        validation_alias=AliasChoices(
            "qwen_context_window_override",
            "QWEN_CONTEXT_WINDOW_OVERRIDE",
        ),
        description=(
            "Explicit context window exposed by the configured private Qwen "
            "deployment. Leave unset to use exact public model metadata only."
        ),
    )
    qwen_thinking_max_output_tokens: int = Field(
        default=81920,
        ge=4096,
        le=81920,
        validation_alias=AliasChoices(
            "qwen_thinking_max_output_tokens",
            "QWEN_THINKING_MAX_OUTPUT_TOKENS",
        ),
        description="Output budget for Qwen Chat turns with thinking enabled.",
    )

    # =====================================================
    # GLM / ZhipuAI Configuration (OpenAI-compatible chat)
    # =====================================================

    glm_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "glm_api_key",
            "GLM_API_KEY",
            "zai_api_key",
            "ZAI_API_KEY",
            "zhipu_api_key",
            "ZHIPU_API_KEY",
        ),
        description="GLM/ZhipuAI API key.",
    )
    glm_base_url: str = Field(
        default="https://api.z.ai/api/paas/v4/",
        validation_alias=AliasChoices("glm_base_url", "GLM_BASE_URL"),
        description="GLM OpenAI-compatible API base URL.",
    )
    glm_model: str = Field(
        default="glm-5.2",
        validation_alias=AliasChoices("glm_model", "GLM_MODEL"),
        description="Default GLM chat model.",
    )
    glm_provider_account_id: str = Field(
        default="glm-platform-default",
        validation_alias=AliasChoices(
            "glm_provider_account_id",
            "GLM_PROVIDER_ACCOUNT_ID",
        ),
        description="Stable account identity used for GLM usage telemetry.",
    )
    glm_provider_billing_timezone: str = Field(
        default="UTC",
        validation_alias=AliasChoices(
            "glm_provider_billing_timezone",
            "GLM_PROVIDER_BILLING_TIMEZONE",
        ),
        description="IANA billing timezone used by the GLM provider account.",
    )
    glm_fallback_model: str | None = Field(
        default="glm-5.1",
        validation_alias=AliasChoices(
            "glm_fallback_model",
            "GLM_FALLBACK_MODEL",
        ),
        description=(
            "Same-provider fallback used only before a fresh chat chain emits "
            "its first event. Set blank to disable."
        ),
    )

    # =====================================================
    # x.ai Agent Tools Configuration (Search & Research)
    # =====================================================

    xai_api_key: str | None = Field(
        default=None,
        description="x.ai API Key (XAI_API_KEY) for Agent Tools",
    )
    xai_model: str = Field(
        default="grok-4.3-latest",
        description="x.ai agent model (grok-4.3-latest)",
    )
    transaction_parse_provider: Literal[
        "glm", "deepseek", "qwen", "openai", "chatgpt"
    ] = Field(
        default="deepseek",
        validation_alias=AliasChoices(
            "transaction_parse_provider", "TRANSACTION_PARSE_PROVIDER"
        ),
        description="Provider for the transaction parsing model slot.",
    )
    transaction_parse_model: str = Field(
        default="deepseek-flash",
        validation_alias=AliasChoices(
            "transaction_parse_model", "TRANSACTION_PARSE_MODEL"
        ),
        description="Model id for the transaction parsing model slot.",
    )
    csv_import_provider: (
        Literal["glm", "deepseek", "qwen", "openai", "chatgpt"] | None
    ) = Field(
        default=None,
        validation_alias=AliasChoices("csv_import_provider", "CSV_IMPORT_PROVIDER"),
        description="Dedicated provider override for CSV import AI.",
    )
    csv_import_model: str | None = Field(
        default=None,
        validation_alias=AliasChoices("csv_import_model", "CSV_IMPORT_MODEL"),
        description="Dedicated model override for CSV import AI.",
    )
    xai_reasoning_model: str = Field(
        default="grok-4.3-latest",
        description="x.ai reasoning model for Responses-native deep analysis",
    )
    xai_inline_citations_enabled: bool = Field(
        default=True,
        description="Enable inline citations in agent responses",
    )
    dev_bearer_fallback_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "dev_bearer_fallback_enabled",
            "VESTRY_DEV_BEARER_FALLBACK_ENABLED",
        ),
        description=(
            "Allow arbitrary bearer tokens only for explicit local development "
            "when Supabase auth and VESTRY_API_TOKEN are both unavailable."
        ),
    )
    xai_max_turns: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Maximum agent turns (each turn can have parallel tool calls)",
    )

    # =====================================================
    # Attribution shadow semantic evaluator
    # =====================================================

    attribution_evaluator_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "attribution_evaluator_enabled",
            "ATTRIBUTION_EVALUATOR_ENABLED",
        ),
        description=(
            "Enable asynchronous claim-to-evidence semantic evaluation after "
            "the user-visible answer has been finalized."
        ),
    )
    attribution_evaluator_model: str = Field(
        default="glm-5.2",
        validation_alias=AliasChoices(
            "attribution_evaluator_model",
            "ATTRIBUTION_EVALUATOR_MODEL",
        ),
        description="GLM model used by the asynchronous attribution evaluator.",
    )

    # =====================================================
    # Chat Context Compaction
    # =====================================================

    context_compaction_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "context_compaction_enabled", "CONTEXT_COMPACTION_ENABLED"
        ),
        description=(
            "Enable explicit session-history compaction using context_checkpoint "
            "replacement history."
        ),
    )
    # =====================================================
    # Skill Discovery (Layer 3 — background fast classifier)
    # =====================================================

    skill_discovery_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "skill_discovery_enabled", "SKILL_DISCOVERY_ENABLED"
        ),
        description=(
            "Enable the concurrent fast-model skill discovery pass that runs "
            "during bootstrap and injects a 'Recommended for this turn' hint "
            "into the synthesis system prompt. When disabled, skill activation "
            "falls back to the full catalog + general blocking mandate (Layers "
            "1 + 2) only."
        ),
    )
    turn_opening_provider: Literal[
        "gemini", "glm", "deepseek", "qwen", "openai", "chatgpt"
    ] = Field(
        default="glm",
        validation_alias=AliasChoices(
            "turn_opening_provider",
            "TURN_OPENING_PROVIDER",
        ),
        description="Provider for the admission-route classifier.",
    )
    turn_opening_model: str = Field(
        default="glm-4.7-flash",
        validation_alias=AliasChoices(
            "turn_opening_model",
            "TURN_OPENING_MODEL",
        ),
        description="Model for the admission-route classifier.",
    )
    skill_discovery_provider: Literal[
        "gemini", "glm", "deepseek", "qwen", "openai", "chatgpt"
    ] = Field(
        default="qwen",
        validation_alias=AliasChoices(
            "skill_discovery_provider",
            "SKILL_DISCOVERY_PROVIDER",
        ),
        description="Provider for the skill discovery classifier.",
    )
    skill_discovery_model: str = Field(
        default="Qwen3.6-27B",
        validation_alias=AliasChoices("skill_discovery_model", "SKILL_DISCOVERY_MODEL"),
        description="Model id for the skill discovery classifier.",
    )
    session_title_provider: Literal[
        "gemini", "glm", "deepseek", "qwen", "openai", "chatgpt"
    ] = Field(
        default="qwen",
        validation_alias=AliasChoices(
            "session_title_provider",
            "SESSION_TITLE_PROVIDER",
        ),
        description="Provider for post-turn session title generation.",
    )
    session_title_model: str = Field(
        default="Qwen3.6-27B",
        validation_alias=AliasChoices(
            "session_title_model",
            "SESSION_TITLE_MODEL",
        ),
        description="Model for post-turn session title generation.",
    )

    # =====================================================
    # CSV Import Worker Configuration
    # =====================================================

    celery_broker_url: str = Field(
        default="redis://localhost:6379/0",
        validation_alias=AliasChoices("celery_broker_url", "CELERY_BROKER_URL"),
        description="Celery broker used by the CSV import worker.",
    )
    celery_result_backend: str = Field(
        default="redis://localhost:6379/1",
        validation_alias=AliasChoices(
            "celery_result_backend",
            "CELERY_RESULT_BACKEND",
        ),
        description="Ephemeral Celery result backend used for workflow coordination.",
    )
    celery_result_expires_seconds: int = Field(
        default=3600,
        ge=60,
        validation_alias=AliasChoices(
            "celery_result_expires_seconds",
            "CELERY_RESULT_EXPIRES_SECONDS",
        ),
        description="Seconds to retain ephemeral Celery workflow results.",
    )
    csv_import_task_soft_time_limit_seconds: int = Field(
        default=6900,
        ge=1,
        validation_alias=AliasChoices(
            "csv_import_task_soft_time_limit_seconds",
            "CSV_IMPORT_TASK_SOFT_TIME_LIMIT_SECONDS",
        ),
        description="Soft execution limit for CSV import tasks.",
    )
    csv_import_task_time_limit_seconds: int = Field(
        default=7200,
        ge=1,
        validation_alias=AliasChoices(
            "csv_import_task_time_limit_seconds",
            "CSV_IMPORT_TASK_TIME_LIMIT_SECONDS",
        ),
        description="Hard execution limit for CSV import tasks.",
    )
    csv_import_ai_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "csv_import_ai_enabled",
            "CSV_IMPORT_AI_ENABLED",
        ),
        description=(
            "Use the configured LLM to analyze CSV headers and transaction rows."
        ),
    )
    csv_import_ai_chunk_max_rows: int = Field(
        default=24,
        ge=1,
        le=10000,
        validation_alias=AliasChoices(
            "csv_import_ai_chunk_max_rows",
            "CSV_IMPORT_AI_CHUNK_MAX_ROWS",
        ),
        description=(
            "Maximum structurally representative CSV rows sent for AI schema "
            "fallback. Full-file statistics are computed deterministically."
        ),
    )
    csv_import_ai_chunk_max_characters: int = Field(
        default=150000,
        ge=1000,
        validation_alias=AliasChoices(
            "csv_import_ai_chunk_max_characters",
            "CSV_IMPORT_AI_CHUNK_MAX_CHARACTERS",
        ),
        description="Approximate raw cell-character budget for one AI mapping chunk.",
    )
    csv_import_ai_max_concurrency: int = Field(
        default=4,
        ge=1,
        le=16,
        validation_alias=AliasChoices(
            "csv_import_ai_max_concurrency",
            "CSV_IMPORT_AI_MAX_CONCURRENCY",
        ),
        description="Maximum concurrent AI mapping chunk requests per import.",
    )
    csv_import_semantic_chunk_max_rows: int = Field(
        default=25,
        ge=1,
        le=500,
        validation_alias=AliasChoices(
            "csv_import_semantic_chunk_max_rows",
            "CSV_IMPORT_SEMANTIC_CHUNK_MAX_ROWS",
        ),
        description="Maximum uncertain transaction rows in one deep semantic pass.",
    )
    csv_import_semantic_chunk_max_characters: int = Field(
        default=30000,
        ge=1000,
        validation_alias=AliasChoices(
            "csv_import_semantic_chunk_max_characters",
            "CSV_IMPORT_SEMANTIC_CHUNK_MAX_CHARACTERS",
        ),
        description="Approximate character budget for one deep semantic pass.",
    )
    csv_import_semantic_escalation_threshold: int = Field(
        default=100,
        ge=1,
        validation_alias=AliasChoices(
            "csv_import_semantic_escalation_threshold",
            "CSV_IMPORT_SEMANTIC_ESCALATION_THRESHOLD",
        ),
        description=(
            "Trigger a third AI review when more rows than this still need "
            "semantic confirmation."
        ),
    )
    csv_import_ai_rate_limit_max_attempts: int = Field(
        default=16,
        ge=2,
        le=20,
        validation_alias=AliasChoices(
            "csv_import_ai_rate_limit_max_attempts",
            "CSV_IMPORT_AI_RATE_LIMIT_MAX_ATTEMPTS",
        ),
        description=(
            "Maximum attempts for one semantic batch when the LLM returns 429."
        ),
    )
    csv_import_ai_rate_limit_base_delay_seconds: float = Field(
        default=15.0,
        ge=0.1,
        validation_alias=AliasChoices(
            "csv_import_ai_rate_limit_base_delay_seconds",
            "CSV_IMPORT_AI_RATE_LIMIT_BASE_DELAY_SECONDS",
        ),
        description="Initial cooldown after an LLM semantic-analysis 429.",
    )
    csv_import_ai_rate_limit_max_delay_seconds: float = Field(
        default=300.0,
        ge=1.0,
        validation_alias=AliasChoices(
            "csv_import_ai_rate_limit_max_delay_seconds",
            "CSV_IMPORT_AI_RATE_LIMIT_MAX_DELAY_SECONDS",
        ),
        description="Maximum exponential cooldown between semantic-analysis retries.",
    )
    csv_review_resolution_min_confidence: float = Field(
        default=0.75,
        ge=0.0,
        le=1.0,
        validation_alias=AliasChoices(
            "csv_review_resolution_min_confidence",
            "CSV_REVIEW_RESOLUTION_MIN_CONFIDENCE",
        ),
        description=(
            "Minimum model confidence required before a CSV review proposal can "
            "be marked resolved. Lower-confidence rows remain needs_user."
        ),
    )
    # =====================================================
    # Ledger PostgreSQL Configuration
    # =====================================================

    ledger_db_mode: Literal["local", "cloud", "custom"] = Field(
        default="custom",
        validation_alias=AliasChoices(
            "ledger_db_mode",
            "LEDGER_DB_MODE",
            "VESTRY_LEDGER_DB_MODE",
        ),
        description=(
            "Ledger database profile. local uses LEDGER_DB_LOCAL_DSN, cloud uses "
            "LEDGER_DB_CLOUD_DSN, custom preserves the legacy LEDGER_DB_DSN override."
        ),
    )
    ledger_db_dsn_override: str | None = Field(
        default=None,
        validation_alias=AliasChoices("ledger_db_dsn", "LEDGER_DB_DSN"),
        description="Legacy/custom PostgreSQL DSN override for the ledger database.",
    )
    database_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("database_url", "DATABASE_URL"),
        description=(
            "Generic platform PostgreSQL DSN. Used only as a fallback when an "
            "explicit ledger DSN is not configured."
        ),
    )
    ledger_db_local_dsn: str = Field(
        default="postgresql://vestry:vestry_password@localhost:5434/vestry_ledger",
        validation_alias=AliasChoices("ledger_db_local_dsn", "LEDGER_DB_LOCAL_DSN"),
        description="Local PostgreSQL DSN for the ledger database.",
    )
    ledger_db_cloud_dsn: str | None = Field(
        default=None,
        validation_alias=AliasChoices("ledger_db_cloud_dsn", "LEDGER_DB_CLOUD_DSN"),
        description="Cloud PostgreSQL DSN for the ledger database.",
    )
    ledger_db_schema_override: str | None = Field(
        default=None,
        validation_alias=AliasChoices("ledger_db_schema", "LEDGER_DB_SCHEMA"),
        description="Legacy/custom schema search path for the ledger database.",
    )
    ledger_db_local_schema: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "ledger_db_local_schema",
            "LEDGER_DB_LOCAL_SCHEMA",
        ),
        description="Schema search path for the local ledger database.",
    )
    ledger_db_cloud_schema: str | None = Field(
        default="app",
        validation_alias=AliasChoices(
            "ledger_db_cloud_schema",
            "LEDGER_DB_CLOUD_SCHEMA",
        ),
        description=(
            "Schema search path for the cloud ledger database. Supabase uses app."
        ),
    )
    ledger_db_pool_size_override: int | None = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("ledger_db_pool_size", "LEDGER_DB_POOL_SIZE"),
        description="Legacy/custom SQLAlchemy ledger DB base pool size override.",
    )
    ledger_db_local_pool_size: int = Field(
        default=4,
        ge=1,
        validation_alias=AliasChoices(
            "ledger_db_local_pool_size",
            "LEDGER_DB_LOCAL_POOL_SIZE",
        ),
        description="Base SQLAlchemy connection pool size for local ledger DB.",
    )
    ledger_db_cloud_pool_size: int = Field(
        default=20,
        ge=1,
        validation_alias=AliasChoices(
            "ledger_db_cloud_pool_size",
            "LEDGER_DB_CLOUD_POOL_SIZE",
        ),
        description=("Base SQLAlchemy connection pool size for cloud ledger DB."),
    )
    ledger_db_max_overflow_override: int | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices(
            "ledger_db_max_overflow",
            "LEDGER_DB_MAX_OVERFLOW",
        ),
        description="Legacy/custom ledger DB max_overflow override.",
    )
    ledger_db_local_max_overflow: int = Field(
        default=2,
        ge=0,
        validation_alias=AliasChoices(
            "ledger_db_local_max_overflow",
            "LEDGER_DB_LOCAL_MAX_OVERFLOW",
        ),
        description="Additional local ledger DB connections allowed above pool_size.",
    )
    ledger_db_cloud_max_overflow: int = Field(
        default=10,
        ge=0,
        validation_alias=AliasChoices(
            "ledger_db_cloud_max_overflow",
            "LEDGER_DB_CLOUD_MAX_OVERFLOW",
        ),
        description="Additional cloud ledger DB connections allowed above pool_size.",
    )
    ledger_db_pool_timeout_override: int | None = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices(
            "ledger_db_pool_timeout",
            "LEDGER_DB_POOL_TIMEOUT",
        ),
        description="Legacy/custom ledger DB pool timeout override.",
    )
    ledger_db_local_pool_timeout: int = Field(
        default=10,
        ge=1,
        validation_alias=AliasChoices(
            "ledger_db_local_pool_timeout",
            "LEDGER_DB_LOCAL_POOL_TIMEOUT",
        ),
        description="Seconds to wait for an available local ledger DB connection.",
    )
    ledger_db_cloud_pool_timeout: int = Field(
        default=20,
        ge=1,
        validation_alias=AliasChoices(
            "ledger_db_cloud_pool_timeout",
            "LEDGER_DB_CLOUD_POOL_TIMEOUT",
        ),
        description="Seconds to wait for an available cloud ledger DB connection.",
    )
    ledger_db_pool_pre_ping_override: bool | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "ledger_db_pool_pre_ping",
            "LEDGER_DB_POOL_PRE_PING",
        ),
        description="Legacy/custom SQLAlchemy pool_pre_ping override.",
    )
    ledger_db_local_pool_pre_ping: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "ledger_db_local_pool_pre_ping",
            "LEDGER_DB_LOCAL_POOL_PRE_PING",
        ),
        description="Whether local ledger DB pool checkouts should pre-ping.",
    )
    ledger_db_cloud_pool_pre_ping: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "ledger_db_cloud_pool_pre_ping",
            "LEDGER_DB_CLOUD_POOL_PRE_PING",
        ),
        description="Whether cloud ledger DB pool checkouts should pre-ping.",
    )
    ledger_db_statement_cache_size_override: int | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices(
            "ledger_db_statement_cache_size",
            "LEDGER_DB_STATEMENT_CACHE_SIZE",
        ),
        description="Legacy/custom asyncpg statement cache size override.",
    )
    ledger_db_cloud_statement_cache_size: int | None = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices(
            "ledger_db_cloud_statement_cache_size",
            "LEDGER_DB_CLOUD_STATEMENT_CACHE_SIZE",
        ),
        description=(
            "asyncpg statement cache size for cloud ledger DB. Supabase "
            "transaction-mode pooler requires 0."
        ),
    )
    account_monthly_token_limit: int = Field(
        default=2_000_000_000,
        gt=0,
        validation_alias=AliasChoices(
            "account_monthly_token_limit", "VESTRY_ACCOUNT_MONTHLY_TOKEN_LIMIT"
        ),
        description="Account AI allowance per actor-local calendar month.",
    )
    recurring_auto_post_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "recurring_auto_post_enabled",
            "RECURRING_AUTO_POST_ENABLED",
            "subscription_auto_post_enabled",
            "SUBSCRIPTION_AUTO_POST_ENABLED",
        ),
        description=(
            "Run the periodic subscription and installment auto-post loop in this "
            "backend process. Enable this in only one stage per database."
        ),
    )

    user_avatar_upload_root: str = Field(
        default="data/user_uploads",
        validation_alias=AliasChoices(
            "user_avatar_upload_root",
            "VESTRY_USER_UPLOAD_ROOT",
        ),
        description=(
            "Directory for user-uploaded assets (avatars). Mounted at /uploads "
            "with files under avatars/<user_id>.<ext>."
        ),
    )

    automation_root: str = Field(
        default="~/.vestry/automations",
        validation_alias=AliasChoices(
            "automation_root",
            "VESTRY_AUTOMATION_ROOT",
        ),
        description=(
            "Local root for per-Automation memory.md files. Electron points "
            "this at the app data home; the default is for API/dev runs."
        ),
    )

    # Historical cost reconciliation only; no Voyage inference or embedding client.
    voyage_provider_account_id: str = Field(
        default="voyage-platform-default",
        validation_alias=AliasChoices(
            "voyage_provider_account_id",
            "VOYAGE_PROVIDER_ACCOUNT_ID",
        ),
        description="Stable account identity used for Voyage usage telemetry.",
    )
    voyage_provider_billing_timezone: str = Field(
        default="UTC",
        validation_alias=AliasChoices(
            "voyage_provider_billing_timezone",
            "VOYAGE_PROVIDER_BILLING_TIMEZONE",
        ),
        description="IANA billing timezone used by the Voyage provider account.",
    )

    memories: MemoryConfig = Field(
        default_factory=MemoryConfig,
        validation_alias=AliasChoices("memories", "VESTRY_MEMORIES"),
        description="Personal knowledge maintenance and background job configuration.",
    )

    memory_root: str = Field(default="~/.vestry/memory", alias="VESTRY_MEMORY_ROOT")

    analysis_workspace_root: str = Field(
        default="~/.vestry/analysis-workspaces",
        validation_alias=AliasChoices(
            "analysis_workspace_root",
            "VESTRY_ANALYSIS_WORKSPACE_ROOT",
        ),
        description=(
            "Private root for persistent code analysis workspaces. Electron "
            "points this at the app data home; the default is for API/dev runs."
        ),
    )
    analysis_terminate_grace_seconds: float = Field(
        default=0.5,
        gt=0.0,
        le=10.0,
        validation_alias=AliasChoices(
            "analysis_terminate_grace_seconds",
            "VESTRY_ANALYSIS_TERMINATE_GRACE_SECONDS",
        ),
        description=(
            "Grace interval between terminating and killing one generated analysis "
            "process domain."
        ),
    )

    proposal_store_backend: Literal["postgres", "memory"] = Field(
        default="postgres",
        validation_alias=AliasChoices(
            "proposal_store_backend",
            "VESTRY_PROPOSAL_STORE_BACKEND",
        ),
        description=(
            "Ledger proposal persistence: postgres (tables on ledger DB) or "
            "memory (process-local; for tests without DB)."
        ),
    )

    supabase_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "supabase_url", "SUPABASE_URL", "VITE_SUPABASE_URL"
        ),
        description="Supabase project URL used to verify product-user access tokens.",
    )
    supabase_jwt_audience: str = Field(
        default="authenticated",
        validation_alias=AliasChoices("supabase_jwt_audience", "SUPABASE_JWT_AUDIENCE"),
        description="Expected audience for Supabase Auth access tokens.",
    )
    supabase_jwks_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("supabase_jwks_url", "SUPABASE_JWKS_URL"),
        description="Optional override for the Supabase Auth JWKS endpoint.",
    )
    supabase_secret_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("supabase_secret_key", "SUPABASE_SECRET_KEY"),
        description=(
            "Server-only Supabase secret key for Storage writes and maintenance tasks."
        ),
    )
    supabase_storage_avatar_bucket: str = Field(
        default="avatars",
        validation_alias=AliasChoices(
            "supabase_storage_avatar_bucket",
            "SUPABASE_STORAGE_AVATAR_BUCKET",
        ),
        description="Supabase Storage bucket for public user avatars.",
    )
    runtime_schema_bootstrap_override: bool | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "runtime_schema_bootstrap_enabled",
            "RUNTIME_SCHEMA_BOOTSTRAP_ENABLED",
        ),
        description=(
            "Legacy/custom override for RuntimeStore startup table bootstrap. "
            "When None, resolves from runtime_db_mode "
            "(local=True, cloud=False, custom=True)."
        ),
    )

    @field_validator("proposal_store_backend", mode="before")
    @classmethod
    def _normalize_proposal_store_backend(cls, value: object) -> object:
        if isinstance(value, str):
            v = value.strip().lower()
            if v in ("postgres", "postgresql", "db"):
                return "postgres"
            if v in ("memory", "mem", "inmemory"):
                return "memory"
        return value

    # =====================================================
    # Quant Configuration
    # =====================================================

    default_reporting_currency: str = Field(
        default="HKD",
        validation_alias=AliasChoices(
            "default_reporting_currency", "DEFAULT_REPORTING_CURRENCY"
        ),
        description="Default reporting currency for financial calculations",
    )
    default_rates: dict[str, float] = Field(
        default_factory=lambda: {
            "HKD": 1.0,
            "USD": 7.8,
            "JPY": 0.051,
            "CNY": 1.08,
        },
        description="Default FX rates to reporting currency",
    )

    # Canonical chat, approvals and application state in PostgreSQL.

    runtime_db_mode: Literal["local", "cloud", "custom"] = Field(
        default="local",
        validation_alias=AliasChoices(
            "runtime_db_mode",
            "RUNTIME_DB_MODE",
            "VESTRY_RUNTIME_DB_MODE",
        ),
        description=(
            "runtime database profile. local uses RUNTIME_DB_LOCAL_DSN, cloud uses "
            "RUNTIME_DB_CLOUD_DSN, custom uses RUNTIME_DB_DSN."
        ),
    )
    runtime_db_dsn_override: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "runtime_db_dsn_override",
            "RUNTIME_DB_DSN",
        ),
        description=(
            "Explicit PostgreSQL DSN for runtime. Active only "
            "when runtime_db_mode=custom."
        ),
    )
    runtime_db_local_dsn: str = Field(
        default="postgresql://vestry:vestry_password@localhost:5433/vestry_rag",
        validation_alias=AliasChoices("runtime_db_local_dsn", "RUNTIME_DB_LOCAL_DSN"),
        description=("Local PostgreSQL DSN for the runtime database (PostgreSQL)."),
    )
    runtime_db_cloud_dsn: str | None = Field(
        default=None,
        validation_alias=AliasChoices("runtime_db_cloud_dsn", "RUNTIME_DB_CLOUD_DSN"),
        description=(
            "Cloud PostgreSQL DSN for the runtime database. Typically Supabase's "
            "transaction-mode pooler (port 6543) connecting as vestry_memory."
        ),
    )
    runtime_db_notification_dsn: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "runtime_db_notification_dsn",
            "RUNTIME_DB_NOTIFICATION_DSN",
        ),
        description=(
            "Session-capable PostgreSQL DSN used by LISTEN/NOTIFY transports. "
            "Required in cloud mode when RUNTIME_DB_CLOUD_DSN uses a transaction-mode "
            "pooler; local and custom modes reuse their primary runtime DSN."
        ),
    )
    runtime_db_local_schema_bootstrap: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "runtime_db_local_schema_bootstrap",
            "RUNTIME_DB_LOCAL_SCHEMA_BOOTSTRAP",
        ),
        description=(
            "Whether RuntimeStore should create/alter runtime tables at startup in "
            "local mode. Local Docker uses the vestry superuser, so True is safe."
        ),
    )
    runtime_db_cloud_schema_bootstrap: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "runtime_db_cloud_schema_bootstrap",
            "RUNTIME_DB_CLOUD_SCHEMA_BOOTSTRAP",
        ),
        description=(
            "Whether RuntimeStore should create/alter runtime tables at startup in "
            "cloud mode. Supabase's vestry_memory has no CREATE rights; keep False."
        ),
    )
    runtime_db_statement_cache_size_override: int | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices(
            "runtime_db_statement_cache_size",
            "RUNTIME_DB_STATEMENT_CACHE_SIZE",
        ),
        description=(
            "Legacy/custom asyncpg statement cache size override for runtime pools."
        ),
    )
    runtime_db_cloud_statement_cache_size: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices(
            "runtime_db_cloud_statement_cache_size",
            "RUNTIME_DB_CLOUD_STATEMENT_CACHE_SIZE",
        ),
        description=(
            "asyncpg statement cache size for the cloud runtime pool. Supabase's "
            "transaction-mode pooler requires 0."
        ),
    )

    default_user_id: str = Field(
        default="default",
        min_length=1,
        max_length=64,
        validation_alias=AliasChoices("default_user_id", "VESTRY_DEFAULT_USER_ID"),
        description=(
            "Single-tenant identity used by RuntimeStore for conversation history "
            "and ordinary application state. Memory V2 files and jobs are scoped "
            "to the authenticated actor."
        ),
    )

    # =====================================================
    # OpenTelemetry Configuration (Observability)
    # =====================================================

    otel_exporter_otlp_endpoint: str | None = Field(
        default=None,
        description=(
            "OpenTelemetry OTLP exporter endpoint "
            "(e.g., http://localhost:4317 for gRPC, "
            "http://localhost:4318 for HTTP)"
        ),
    )
    otel_service_name: str = Field(
        default="vestry-brain",
        description="Service name for OpenTelemetry traces",
    )
    otel_exporter_otlp_protocol: Literal["grpc", "http/protobuf", "http/json"] = Field(
        default="grpc",
        description="OTLP exporter protocol (grpc, http/protobuf, or http/json)",
    )
    otel_exporter_otlp_insecure: bool = Field(
        default=True,
        description="Use insecure connection for OTLP exporter (for local development)",
    )

    # =====================================================
    # Agent Behavior Configuration
    # =====================================================

    parallel_tool_calls: bool = Field(
        default=True,
        validation_alias=AliasChoices("parallel_tool_calls", "PARALLEL_TOOL_CALLS"),
        description=(
            "Request sequential tool generation from providers that support it and "
            "always execute handlers sequentially when false. Providers that ignore "
            "the request setting may still emit multiple calls in one model turn, "
            "but their handlers run one at a time."
        ),
    )

    # =====================================================
    # Admin / CORS
    # =====================================================

    cors_allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"],
        validation_alias=AliasChoices(
            "cors_allowed_origins",
            "CORS_ALLOWED_ORIGINS",
            "VESTRY_CORS_ORIGINS",
        ),
        description=(
            "Allowed origins for CORS, encoded as a JSON string array in env. "
            "Defaults to local Vite dev. Required for cookie-session admin "
            "auth: browsers reject `allow_origins=['*']` together with "
            "`allow_credentials=True`, silently breaking cookie flows."
        ),
    )
    cors_allowed_origin_regex: str | None = Field(
        default=r"^http://(?:127\.0\.0\.1|localhost):[0-9]+$",
        validation_alias=AliasChoices(
            "cors_allowed_origin_regex",
            "CORS_ALLOWED_ORIGIN_REGEX",
            "VESTRY_CORS_ORIGIN_REGEX",
        ),
        description=(
            "Optional CORS origin regex. The default admits Vestry's dynamic local "
            "desktop renderer origin while bearer authentication still protects data."
        ),
    )

    # =====================================================
    # Application Configuration
    # =====================================================

    debug: bool = Field(
        default=False,
        description="Enable debug mode",
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(
        default="INFO",
        description="Logging level",
    )
    log_format: Literal["pretty", "json", "console"] = Field(
        default="json",
        description=(
            "Log format: 'pretty' for human-readable (development), "
            "'json' for machine-readable (production)"
        ),
    )

    # =====================================================
    # Validators
    # =====================================================

    @field_validator("default_reporting_currency")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        """Ensure currency code is uppercase and 3 characters."""
        v = v.upper().strip()
        if len(v) != 3:
            raise ValueError("Currency code must be 3 characters (e.g., USD, HKD)")
        return v

    @model_validator(mode="after")
    def _validate_csv_import_task_time_limits(self) -> "Settings":
        if (
            self.csv_import_task_time_limit_seconds
            <= self.csv_import_task_soft_time_limit_seconds
        ):
            raise ValueError(
                "CSV import hard task time limit must be greater than "
                "the soft time limit"
            )
        return self

    @model_validator(mode="after")
    def _local_runtime_databases(self) -> "Settings":
        if self.runtime_mode == "local_app":
            object.__setattr__(self, "ledger_db_mode", "local")
            object.__setattr__(self, "runtime_db_mode", "local")
            object.__setattr__(self, "runtime_db_local_schema_bootstrap", True)
        return self

    @model_validator(mode="after")
    def _require_session_notifications_for_cloud_rag(self) -> "Settings":
        if self.runtime_db_mode == "cloud" and not self.runtime_db_notification_dsn:
            raise ValueError(
                "RUNTIME_DB_NOTIFICATION_DSN is required in cloud mode because "
                "RUNTIME_DB_CLOUD_DSN may use a transaction-mode pooler"
            )
        return self

    # =====================================================
    # Computed Properties
    # =====================================================

    @property
    def is_local_app_runtime(self) -> bool:
        return self.runtime_mode == "local_app"

    @property
    def is_public_site_runtime(self) -> bool:
        return self.runtime_mode == "public_site"

    @property
    def is_llm_configured(self) -> bool:
        """Check if LLM is configured for the selected provider."""
        if self.inference_mode == "managed":
            return bool(self.inference_gateway_url)
        if self.llm_provider == "openai":
            return bool(self.openai_api_key)
        if self.llm_provider == "chatgpt":
            # OAuth availability belongs to the authenticated actor, not the
            # process-wide deployment settings reported at startup.
            return False
        if self.llm_provider == "xai":
            return bool(self.xai_api_key or self.grok_api_key)
        if self.llm_provider == "gemini":
            return bool(self.gemini_api_key)
        if self.llm_provider == "glm":
            return bool(self.glm_api_key)
        if self.llm_provider == "deepseek":
            return bool(self.deepseek_api_key)
        if self.llm_provider == "qwen":
            return bool(self.qwen_api_key)
        return False

    @property
    def is_search_configured(self) -> bool:
        """Report transport configuration; account availability is checked online."""
        if self.inference_mode == "managed":
            return bool(self.inference_gateway_url)
        return bool(self.xai_api_key)

    @property
    def is_xai_configured(self) -> bool:
        """Report transport configuration; account availability is checked online."""
        if self.inference_mode == "managed":
            return bool(self.inference_gateway_url)
        return bool(self.xai_api_key)

    @property
    def is_otel_configured(self) -> bool:
        """Check if OpenTelemetry is configured."""
        return bool(self.otel_exporter_otlp_endpoint)

    @property
    def ledger_db_dsn(self) -> str:
        """Resolve the active ledger DSN from the selected DB profile."""
        if self.ledger_db_mode == "local":
            return self.ledger_db_local_dsn
        if self.ledger_db_mode == "cloud":
            dsn = self.ledger_db_cloud_dsn or self.database_url
            if not dsn:
                raise ValueError(
                    "LEDGER_DB_MODE=cloud requires LEDGER_DB_CLOUD_DSN or DATABASE_URL"
                )
            return dsn
        return (
            self.ledger_db_dsn_override or self.database_url or self.ledger_db_local_dsn
        )

    @property
    def ledger_db_schema(self) -> str | None:
        """Resolve the active ledger schema for migrations and runtime search path."""
        if self.ledger_db_mode == "local":
            return self.ledger_db_local_schema
        if self.ledger_db_mode == "cloud":
            return self.ledger_db_cloud_schema
        return self.ledger_db_schema_override

    @property
    def ledger_db_pool_size(self) -> int:
        """Resolve SQLAlchemy pool size from the active ledger DB profile."""
        if self.ledger_db_pool_size_override is not None:
            return self.ledger_db_pool_size_override
        if self.ledger_db_mode == "cloud":
            return self.ledger_db_cloud_pool_size
        return self.ledger_db_local_pool_size

    @property
    def ledger_db_max_overflow(self) -> int:
        """Resolve SQLAlchemy max_overflow from the active ledger DB profile."""
        if self.ledger_db_max_overflow_override is not None:
            return self.ledger_db_max_overflow_override
        if self.ledger_db_mode == "cloud":
            return self.ledger_db_cloud_max_overflow
        return self.ledger_db_local_max_overflow

    @property
    def ledger_db_pool_timeout(self) -> int:
        """Resolve SQLAlchemy pool timeout from the active ledger DB profile."""
        if self.ledger_db_pool_timeout_override is not None:
            return self.ledger_db_pool_timeout_override
        if self.ledger_db_mode == "cloud":
            return self.ledger_db_cloud_pool_timeout
        return self.ledger_db_local_pool_timeout

    @property
    def ledger_db_pool_pre_ping(self) -> bool:
        """Resolve SQLAlchemy pool_pre_ping from the active ledger DB profile."""
        if self.ledger_db_pool_pre_ping_override is not None:
            return self.ledger_db_pool_pre_ping_override
        if self.ledger_db_mode == "cloud":
            return self.ledger_db_cloud_pool_pre_ping
        return self.ledger_db_local_pool_pre_ping

    @property
    def ledger_db_statement_cache_size(self) -> int | None:
        """Resolve asyncpg statement cache size for the active ledger DB profile."""
        if self.ledger_db_statement_cache_size_override is not None:
            return self.ledger_db_statement_cache_size_override
        if self.ledger_db_mode == "cloud":
            return self.ledger_db_cloud_statement_cache_size
        return None

    @property
    def runtime_dsn(self) -> str:
        """Resolve the active runtime DSN from the selected DB profile.

        - local: ``runtime_db_local_dsn`` (local PostgreSQL).
        - cloud: ``runtime_db_cloud_dsn`` (Supabase pooler); required when chosen.
        - custom: ``runtime_db_dsn_override`` is required.
        """
        if self.runtime_db_mode == "local":
            return self.runtime_db_local_dsn
        if self.runtime_db_mode == "cloud":
            if not self.runtime_db_cloud_dsn:
                raise ValueError("RUNTIME_DB_MODE=cloud requires RUNTIME_DB_CLOUD_DSN")
            return self.runtime_db_cloud_dsn
        if self.runtime_db_dsn_override:
            return self.runtime_db_dsn_override
        raise ValueError("RUNTIME_DB_MODE=custom requires RUNTIME_DB_DSN")

    @property
    def runtime_schema_bootstrap_enabled(self) -> bool:
        """Resolve whether RuntimeStore may CREATE/ALTER runtime tables at startup.

        Cloud mode defaults to False because ``vestry_memory`` has no CREATE
        rights on Supabase. Local and custom modes default to True so the
        first-run experience on Docker keeps the table-bootstrap convenience.
        """
        if self.runtime_schema_bootstrap_override is not None:
            return self.runtime_schema_bootstrap_override
        if self.runtime_db_mode == "cloud":
            return self.runtime_db_cloud_schema_bootstrap
        if self.runtime_db_mode == "local":
            return self.runtime_db_local_schema_bootstrap
        return True

    @property
    def runtime_statement_cache_size(self) -> int | None:
        """Resolve asyncpg statement cache size for runtime pools.

        Local mode returns None (asyncpg default; prepared statements are fine
        against a normal PG connection). Cloud mode returns 0 because Supabase's
        transaction-mode pooler rotates physical connections per txn. Custom
        mode also defaults to 0 to preserve the pre-profile hardcoded behavior.
        """
        if self.runtime_db_statement_cache_size_override is not None:
            return self.runtime_db_statement_cache_size_override
        if self.runtime_db_mode == "cloud":
            return self.runtime_db_cloud_statement_cache_size
        if self.runtime_db_mode == "local":
            return None
        return 0

    def gemini_openai_compatible_base(self) -> str:
        """Return the Gemini OpenAI SDK base for Google AI Studio or Vertex."""
        native = self.gemini_base_url
        if native and "aiplatform.googleapis.com" in native:
            root = native.rstrip("/")
            if root.endswith("/endpoints/openapi"):
                return root
            if "/v1beta1/" in root:
                root = root.replace("/v1beta1/", "/v1/")
            return f"{root}/endpoints/openapi"
        return "https://generativelanguage.googleapis.com/v1beta/openai/"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """
    Get cached settings instance.

    Uses lru_cache for singleton pattern - settings are loaded once
    and reused across the application.

    Returns:
        Settings: The application settings.
    """
    return Settings()


# Convenience export for direct access
settings = get_settings()


def require_xai_api_key() -> str:
    """
    Get x.ai API key, raising if not configured.

    Raises:
        ValueError: If XAI_API_KEY is not set.
    """
    key = settings.xai_api_key
    if not key:
        raise ValueError(
            "XAI_API_KEY environment variable is required for x.ai Agent Tools. "
            "Set it in config/.env.local or as an environment variable."
        )
    return key


def require_gemini_api_key() -> str:
    """
    Get Gemini API key, raising if not configured.

    Raises:
        ValueError: If GEMINI_API_KEY is not set.
    """
    key = settings.gemini_api_key
    if not key:
        raise ValueError(
            "GEMINI_API_KEY environment variable is required for Google Gemini. "
            "Set it in config/.env.local or as an environment variable."
        )
    return key
