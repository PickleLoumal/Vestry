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

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo root (parent of `vestry/`). Keeps env_file loading valid even if cwd is not project root.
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

    llm_provider: Literal["xai", "gemini", "glm", "deepseek", "qwen"] = Field(
        default="glm",
        validation_alias=AliasChoices("llm_provider", "LLM_PROVIDER"),
        description=(
            "LLM provider: xAI/Grok, Google Gemini, GLM/ZhipuAI, DeepSeek, "
            "or Qwen."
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
        description="Gemini model name (e.g., gemini-3.5-flash, gemini-3-flash-preview, gemini-2.0-flash)",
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
    deepseek_max_tools: int = Field(
        default=128,
        ge=1,
        le=128,
        validation_alias=AliasChoices(
            "deepseek_max_tools",
            "DEEPSEEK_MAX_TOOLS",
        ),
        description="Maximum function declarations sent to DeepSeek.",
    )
    deepseek_tool_schema_max_bytes: int = Field(
        default=196_608,
        ge=1_024,
        validation_alias=AliasChoices(
            "deepseek_tool_schema_max_bytes",
            "DEEPSEEK_TOOL_SCHEMA_MAX_BYTES",
        ),
        description="UTF-8 byte budget for DeepSeek function declarations.",
    )
    deepseek_model: str = Field(
        default="deepseek-v4-flash",
        validation_alias=AliasChoices("deepseek_model", "DEEPSEEK_MODEL"),
        description="Default DeepSeek V4 model",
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
    transaction_parse_provider: Literal["glm", "deepseek", "qwen"] = Field(
        default="qwen",
        validation_alias=AliasChoices(
            "transaction_parse_provider", "TRANSACTION_PARSE_PROVIDER"
        ),
        description="Provider for the transaction parsing model slot.",
    )
    transaction_parse_model: str = Field(
        default="Qwen3.6-27B",
        validation_alias=AliasChoices(
            "transaction_parse_model", "TRANSACTION_PARSE_MODEL"
        ),
        description="Model id for the transaction parsing model slot.",
    )
    csv_import_provider: Literal["glm", "deepseek", "qwen"] | None = Field(
        default=None,
        validation_alias=AliasChoices("csv_import_provider", "CSV_IMPORT_PROVIDER"),
        description=(
            "Dedicated provider override for CSV import AI. When unset, an "
            "explicit legacy GLM_MODEL remains authoritative."
        ),
    )
    csv_import_model: str | None = Field(
        default=None,
        validation_alias=AliasChoices("csv_import_model", "CSV_IMPORT_MODEL"),
        description=(
            "Dedicated model override for CSV import AI. When unset, an "
            "explicit legacy GLM_MODEL remains authoritative."
        ),
    )
    scout_provider: Literal["glm", "deepseek", "qwen"] | None = Field(
        default=None,
        validation_alias=AliasChoices("scout_provider", "SCOUT_PROVIDER"),
        description=(
            "Dedicated provider override for Scout synthesis. When unset, "
            "an explicit legacy GLM_MODEL remains authoritative."
        ),
    )
    scout_model: str | None = Field(
        default=None,
        validation_alias=AliasChoices("scout_model", "SCOUT_MODEL"),
        description=(
            "Dedicated model override for Scout synthesis. When unset, an "
            "explicit legacy GLM_MODEL remains authoritative."
        ),
    )
    xai_reasoning_model: str = Field(
        default="grok-4.3-latest",
        description="x.ai reasoning model for Responses-native deep analysis",
    )
    xai_search_enabled: bool = Field(
        default=True,
        description="Enable x.ai agent search (requires xai_api_key)",
    )
    xai_x_search_enabled: bool = Field(
        default=False,
        description="Enable X/Twitter search for real-time sentiment",
    )
    xai_inline_citations_enabled: bool = Field(
        default=True,
        description="Enable inline citations in agent responses",
    )
    xai_agentic_mode: bool = Field(
        default=False,
        description="Enable full agentic multi-turn execution mode",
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
    turn_opening_provider: Literal["gemini", "glm", "deepseek", "qwen"] = Field(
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
    skill_discovery_provider: Literal["gemini", "glm", "deepseek", "qwen"] = Field(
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
    session_title_provider: Literal["gemini", "glm", "deepseek", "qwen"] = Field(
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
    csv_review_resolution_max_provider_turns: int = Field(
        default=3,
        ge=1,
        le=5,
        validation_alias=AliasChoices(
            "csv_review_resolution_max_provider_turns",
            "CSV_REVIEW_RESOLUTION_MAX_PROVIDER_TURNS",
        ),
        description=(
            "Maximum provider turns for one CSV Review stream when a proposal is "
            "rejected by the typed validator."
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
        default=False,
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
    subscription_auto_post_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "subscription_auto_post_enabled",
            "SUBSCRIPTION_AUTO_POST_ENABLED",
        ),
        description=(
            "Run the periodic subscription auto-post background loop in this "
            "backend process. Enable this in only one stage per database."
        ),
    )
    subscription_auto_post_owner_user_ids: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices(
            "subscription_auto_post_owner_user_ids",
            "SUBSCRIPTION_AUTO_POST_OWNER_USER_IDS",
        ),
        description=(
            "Comma-separated Supabase auth user IDs whose ledgers should be "
            "processed by the background subscription auto-post loop."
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
        description="Server-only Supabase secret key for Storage writes and maintenance tasks.",
    )
    supabase_storage_avatar_bucket: str = Field(
        default="avatars",
        validation_alias=AliasChoices(
            "supabase_storage_avatar_bucket",
            "SUPABASE_STORAGE_AVATAR_BUCKET",
        ),
        description="Supabase Storage bucket for public user avatars.",
    )
    slack_beta_feedback_webhook_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "slack_beta_feedback_webhook_url",
            "SLACK_BETA_FEEDBACK_WEBHOOK_URL",
        ),
        description=(
            "Server-only Slack webhook consumed by the hosted feedback outbox worker."
        ),
    )
    feedback_notification_poll_seconds: float = Field(
        default=10.0,
        ge=1.0,
        le=300.0,
        validation_alias=AliasChoices(
            "feedback_notification_poll_seconds",
            "FEEDBACK_NOTIFICATION_POLL_SECONDS",
        ),
        description="Polling interval for the hosted feedback notification outbox.",
    )
    memory_schema_bootstrap_override: bool | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "memory_schema_bootstrap_enabled",
            "MEMORY_SCHEMA_BOOTSTRAP_ENABLED",
        ),
        description=(
            "Legacy/custom override for MemoryService startup table bootstrap. "
            "When None, resolves from rag_db_mode (local=True, cloud=False, custom=True)."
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

    # =====================================================
    # Voyage AI Configuration (Semantic Router)
    # =====================================================

    voyage_api_key: str | None = Field(
        default=None,
        description="Voyage AI API key for semantic embeddings",
    )
    voyage_model: str = Field(
        default="voyage-finance-2",
        description="Voyage embedding model.",
    )
    voyage_timeout_seconds: float = Field(
        default=15.0,
        gt=0,
        validation_alias=AliasChoices(
            "voyage_timeout_seconds",
            "VOYAGE_TIMEOUT_SECONDS",
        ),
        description="Total timeout for one Voyage embedding request.",
    )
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

    # =====================================================
    # RAG Configuration (PostgreSQL + pgvector)
    # =====================================================

    # =====================================================
    # RAG / Memory PostgreSQL Configuration (mirrors Ledger profile)
    # =====================================================

    rag_db_mode: Literal["local", "cloud", "custom"] = Field(
        default="custom",
        validation_alias=AliasChoices(
            "rag_db_mode",
            "RAG_DB_MODE",
            "VESTRY_RAG_DB_MODE",
        ),
        description=(
            "RAG/memory database profile. local uses RAG_DB_LOCAL_DSN, cloud uses "
            "RAG_DB_CLOUD_DSN, custom preserves the legacy RAG_POSTGRES_DSN / "
            "RAG_POSTGRES_HOST style overrides."
        ),
    )
    rag_db_dsn_override: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "rag_db_dsn_override",
            "rag_postgres_dsn",
            "RAG_POSTGRES_DSN",
            "RAG_DB_DSN",
        ),
        description=(
            "Legacy/custom PostgreSQL DSN override for RAG/memory. Active only "
            "when rag_db_mode=custom."
        ),
    )
    rag_db_local_dsn: str = Field(
        default="postgresql://vestry:vestry_password@localhost:5433/vestry_rag",
        validation_alias=AliasChoices("rag_db_local_dsn", "RAG_DB_LOCAL_DSN"),
        description=(
            "Local PostgreSQL DSN for the RAG/memory database (pgvector container)."
        ),
    )
    rag_db_cloud_dsn: str | None = Field(
        default=None,
        validation_alias=AliasChoices("rag_db_cloud_dsn", "RAG_DB_CLOUD_DSN"),
        description=(
            "Cloud PostgreSQL DSN for the RAG/memory database. Typically Supabase's "
            "transaction-mode pooler (port 6543) connecting as vestry_memory."
        ),
    )
    rag_db_notification_dsn: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "rag_db_notification_dsn",
            "RAG_DB_NOTIFICATION_DSN",
        ),
        description=(
            "Session-capable PostgreSQL DSN used by LISTEN/NOTIFY transports. "
            "Required in cloud mode when RAG_DB_CLOUD_DSN uses a transaction-mode "
            "pooler; local and custom modes reuse their primary RAG DSN."
        ),
    )
    rag_db_local_schema_bootstrap: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "rag_db_local_schema_bootstrap",
            "RAG_DB_LOCAL_SCHEMA_BOOTSTRAP",
        ),
        description=(
            "Whether MemoryService should create/alter RAG tables at startup in "
            "local mode. Local Docker uses the vestry superuser, so True is safe."
        ),
    )
    rag_db_cloud_schema_bootstrap: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "rag_db_cloud_schema_bootstrap",
            "RAG_DB_CLOUD_SCHEMA_BOOTSTRAP",
        ),
        description=(
            "Whether MemoryService should create/alter RAG tables at startup in "
            "cloud mode. Supabase's vestry_memory has no CREATE rights; keep False."
        ),
    )
    rag_db_statement_cache_size_override: int | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices(
            "rag_db_statement_cache_size",
            "RAG_DB_STATEMENT_CACHE_SIZE",
        ),
        description=(
            "Legacy/custom asyncpg statement cache size override for RAG pools."
        ),
    )
    rag_db_cloud_statement_cache_size: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices(
            "rag_db_cloud_statement_cache_size",
            "RAG_DB_CLOUD_STATEMENT_CACHE_SIZE",
        ),
        description=(
            "asyncpg statement cache size for the cloud RAG pool. Supabase's "
            "transaction-mode pooler requires 0."
        ),
    )

    # Custom-mode fallback fields (legacy RAG_POSTGRES_HOST / PORT / USER / ... shape).
    # Only consulted when rag_db_mode=custom AND rag_db_dsn_override is unset.
    rag_postgres_host: str = Field(
        default="localhost",
        description="PostgreSQL host for RAG (custom-mode fallback)",
    )
    rag_postgres_port: int = Field(
        default=5432,
        description="PostgreSQL port for RAG (custom-mode fallback)",
    )
    rag_postgres_user: str = Field(
        default="vestry",
        description="PostgreSQL user for RAG (custom-mode fallback)",
    )
    rag_postgres_password: str = Field(
        default="vestry_password",
        description="PostgreSQL password for RAG (custom-mode fallback)",
    )
    rag_postgres_database: str = Field(
        default="vestry_rag",
        description="PostgreSQL database name for RAG (custom-mode fallback)",
    )
    rag_retrieval_k: int = Field(
        default=12,
        ge=1,
        le=30,
        description="Top-K tool documents to retrieve for RAG. Balance between coverage and relevance.",
    )
    rag_embedding_dim: int = Field(
        default=1024,
        description="Embedding dimension (Voyage AI voyage-3 = 1024)",
    )
    use_tiered_memory: bool = Field(
        default=False,
        description="Enable three-tier memory (short/long/entity). "
        "When False, falls back to flat rag_conversations table.",
    )
    default_user_id: str = Field(
        default="default",
        min_length=1,
        max_length=64,
        validation_alias=AliasChoices("default_user_id", "VESTRY_DEFAULT_USER_ID"),
        description=(
            "Single-tenant identity that owns conversation history, "
            "curated memories, and entity rows. Plumbed into "
            "MemoryService(default_user_id=…) and surfaced via "
            "GET /admin/auth/me so the SPA can pre-select it in the "
            "memory manager. Set VESTRY_DEFAULT_USER_ID to a real name "
            "(e.g. your handle) so future multi-tenant data isn't all "
            "stuck under the literal string 'default'."
        ),
    )
    use_curated_memory: bool = Field(
        default=False,
        description="Enable agent-curated long-term memory (PR2). When True, "
        "MemoryService creates the rag_memory_curated table on startup and "
        "the orchestrator surfaces curated memories in MemoryContext. "
        "Requires use_tiered_memory=True; opt-in until PR3 wires writes.",
    )

    # =====================================================
    # Curated memory write layer (PR3) + organization layer (PR4)
    # =====================================================

    extract_memories_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "extract_memories_enabled", "EXTRACT_MEMORIES_ENABLED"
        ),
        description=(
            "Enable the post-turn MemoryExtractorNode that proposes "
            "curated-memory writes from the just-finished interaction. "
            "Independent of `use_curated_memory` so the `remember` tool "
            "can ship without auto-extraction."
        ),
    )
    extract_memories_throttle_turns: int = Field(
        default=1,
        ge=1,
        le=20,
        validation_alias=AliasChoices(
            "extract_memories_throttle_turns",
            "EXTRACT_MEMORIES_THROTTLE_TURNS",
        ),
        description=(
            "Run the post-turn extractor every N eligible turns. N=1 means "
            "every turn (matches CC's default `tengu_bramble_lintel`)."
        ),
    )
    extract_memories_model: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "extract_memories_model", "EXTRACT_MEMORIES_MODEL"
        ),
        description=(
            "Model id for the extractor LLM. When None, falls back to the "
            "AI critic model (cheap, JSON-friendly)."
        ),
    )
    # =====================================================
    # OpenTelemetry Configuration (Observability)
    # =====================================================

    otel_exporter_otlp_endpoint: str | None = Field(
        default=None,
        description="OpenTelemetry OTLP exporter endpoint (e.g., http://localhost:4317 for gRPC, http://localhost:4318 for HTTP)",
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

    @field_validator("subscription_auto_post_owner_user_ids", mode="before")
    @classmethod
    def _split_subscription_auto_post_owner_user_ids(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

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
        description="Log format: 'pretty' for human-readable (development), 'json' for machine-readable (production)",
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
    def _enforce_curated_memory_prereqs(self) -> "Settings":
        """Auto-promote `use_tiered_memory` when curated memory is on.

        Without this, setting only ``USE_CURATED_MEMORY=true`` (or
        silently downgrades:
        ``get_curated_memory_service()`` returns ``None`` and every
        ``/admin/memory/*`` route 503s with "curated memory or memory
        service unavailable" — a footgun we hit in prod once already.
        Tiered memory is the documented prerequisite, so we just turn
        it on instead of crashing the process.
        """
        if self.use_curated_memory and not self.use_tiered_memory:
            object.__setattr__(self, "use_tiered_memory", True)
        if self.runtime_mode == "local_app":
            object.__setattr__(self, "ledger_db_mode", "local")
            object.__setattr__(self, "rag_db_mode", "local")
            object.__setattr__(self, "rag_db_local_schema_bootstrap", True)
            # The signed desktop bundle intentionally ships without repository
            # .env files. Memory and Dream are core local-product surfaces, so
            # local_app must not silently inherit the server-safe opt-in
            # defaults and advertise both capabilities as unavailable.
            object.__setattr__(self, "use_tiered_memory", True)
            object.__setattr__(self, "use_curated_memory", True)
        return self

    @model_validator(mode="after")
    def _require_session_notifications_for_cloud_rag(self) -> "Settings":
        if self.rag_db_mode == "cloud" and not self.rag_db_notification_dsn:
            raise ValueError(
                "RAG_DB_NOTIFICATION_DSN is required in cloud mode because "
                "RAG_DB_CLOUD_DSN may use a transaction-mode pooler"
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
        """Check if x.ai search is configured."""
        return bool(self.xai_api_key)

    @property
    def is_xai_configured(self) -> bool:
        """Check if x.ai Agent Tools is configured."""
        return bool(self.xai_api_key)

    @property
    def is_voyage_configured(self) -> bool:
        """Check if Voyage AI is configured for semantic routing."""
        return bool(self.voyage_api_key)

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
    def rag_dsn(self) -> str:
        """Resolve the active RAG/memory DSN from the selected DB profile.

        - local: ``rag_db_local_dsn`` (Docker pgvector on port 5433 by default).
        - cloud: ``rag_db_cloud_dsn`` (Supabase pooler); required when chosen.
        - custom: ``rag_db_dsn_override`` if set, else composed from the legacy
          ``RAG_POSTGRES_HOST``/``PORT``/``USER``/``PASSWORD``/``DATABASE`` block.
        """
        if self.rag_db_mode == "local":
            return self.rag_db_local_dsn
        if self.rag_db_mode == "cloud":
            if not self.rag_db_cloud_dsn:
                raise ValueError("RAG_DB_MODE=cloud requires RAG_DB_CLOUD_DSN")
            return self.rag_db_cloud_dsn
        if self.rag_db_dsn_override:
            return self.rag_db_dsn_override
        return (
            f"postgresql://{self.rag_postgres_user}:{self.rag_postgres_password}"
            f"@{self.rag_postgres_host}:{self.rag_postgres_port}/{self.rag_postgres_database}"
        )

    @property
    def memory_schema_bootstrap_enabled(self) -> bool:
        """Resolve whether MemoryService may CREATE/ALTER RAG tables at startup.

        Cloud mode defaults to False because ``vestry_memory`` has no CREATE
        rights on Supabase. Local and custom modes default to True so the
        first-run experience on Docker keeps the table-bootstrap convenience.
        """
        if self.memory_schema_bootstrap_override is not None:
            return self.memory_schema_bootstrap_override
        if self.rag_db_mode == "cloud":
            return self.rag_db_cloud_schema_bootstrap
        if self.rag_db_mode == "local":
            return self.rag_db_local_schema_bootstrap
        return True

    @property
    def rag_statement_cache_size(self) -> int | None:
        """Resolve asyncpg statement cache size for RAG pools.

        Local mode returns None (asyncpg default; prepared statements are fine
        against a normal PG connection). Cloud mode returns 0 because Supabase's
        transaction-mode pooler rotates physical connections per txn. Custom
        mode also defaults to 0 to preserve the pre-profile hardcoded behavior.
        """
        if self.rag_db_statement_cache_size_override is not None:
            return self.rag_db_statement_cache_size_override
        if self.rag_db_mode == "cloud":
            return self.rag_db_cloud_statement_cache_size
        if self.rag_db_mode == "local":
            return None
        return 0

    def gemini_openai_compatible_base(self) -> str:
        """OpenAI SDK base for `llm_provider=gemini` (Google AI Studio vs Vertex openapi)."""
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
