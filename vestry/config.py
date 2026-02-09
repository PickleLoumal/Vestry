"""
Centralized Configuration for Vestry.

Uses pydantic-settings for robust environment variable handling:
- Automatic .env file loading
- Type validation at startup
- Default value fallbacks
- Nested model support
"""

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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
        # Look for .env file in config directory
        env_file=("config/.env.local", "config/.env", ".env"),
        env_file_encoding="utf-8",
        # Case-insensitive environment variable matching
        case_sensitive=False,
        # Extra fields from env are ignored (not errors)
        extra="ignore",
    )

    # =====================================================
    # LLM Provider Configuration
    # =====================================================

    llm_provider: Literal["xai", "gemini"] = Field(
        default="xai",
        validation_alias=AliasChoices("llm_provider", "LLM_PROVIDER"),
        description="LLM provider to use: 'xai' for xAI/Grok, 'gemini' for Google Gemini",
    )

    # =====================================================
    # LLM Configuration (Grok / x.ai)
    # =====================================================

    grok_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("grok_api_key", "GROK_API_KEY", "grok_llm_api_key", "GROK_LLM_API_KEY"),
        description="Grok (xAI) API key",
    )
    grok_base_url: str = Field(
        default="https://api.x.ai/v1",
        validation_alias=AliasChoices("grok_base_url", "GROK_BASE_URL", "grok_llm_base_url", "GROK_LLM_BASE_URL"),
        description="Grok API base URL",
    )
    grok_model: str = Field(
        default="grok-beta",
        validation_alias=AliasChoices("grok_model", "GROK_MODEL", "grok_llm_model", "GROK_LLM_MODEL"),
        description="Grok model name",
    )

    # =====================================================
    # Google Gemini Configuration
    # =====================================================

    gemini_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("gemini_api_key", "GEMINI_API_KEY", "GOOGLE_AI_API_KEY"),
        description="Google Gemini API key",
    )
    gemini_model: str = Field(
        default="gemini-3-flash-preview",
        validation_alias=AliasChoices("gemini_model", "GEMINI_MODEL"),
        description="Gemini model name (e.g., gemini-3-flash-preview, gemini-2.0-flash)",
    )

    # =====================================================
    # x.ai Agent Tools Configuration (Search & Research)
    # =====================================================

    xai_api_key: str | None = Field(
        default=None,
        description="x.ai API Key (XAI_API_KEY) for Agent Tools",
    )
    xai_model: str = Field(
        default="grok-4-1-fast",
        description="x.ai agent model (grok-4-1-fast recommended for agent tools)",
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
    xai_max_turns: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Maximum agent turns (each turn can have parallel tool calls)",
    )

    # =====================================================
    # Firefly III Configuration
    # =====================================================

    firefly_base_url: str = Field(
        default="http://localhost:8080",
        description="Firefly III instance URL",
    )
    firefly_api_token: str | None = Field(
        default=None,
        description="Firefly III personal access token",
    )

    firefly_db_host: str = Field(
        default="ledger_db",
        description="Firefly III Database Host",
    )
    firefly_db_port: int = Field(
        default=3306,
        description="Firefly III Database Port",
    )
    firefly_db_name: str = Field(
        default="firefly",
        description="Firefly III Database Name",
    )
    firefly_db_user: str = Field(
        default="firefly",
        description="Firefly III Database User",
    )
    firefly_db_password: str = Field(
        default="firefly_password",
        description="Firefly III Database Password",
    )

    # =====================================================
    # Quant Configuration
    # =====================================================

    default_base_currency: str = Field(
        default="HKD",
        description="Default currency for financial calculations",
    )
    default_rates: dict[str, float] = Field(
        default_factory=lambda: {
            "HKD": 1.0,
            "USD": 7.8,
            "JPY": 0.051,
            "CNY": 1.08,
        },
        description="Default FX rates to base currency",
    )

    # =====================================================
    # Voyage AI Configuration (Semantic Router)
    # =====================================================

    voyage_api_key: str | None = Field(
        default=None,
        description="Voyage AI API key for semantic embeddings",
    )
    voyage_model: str = Field(
        default="voyage-3",
        description="Voyage AI embedding model (voyage-3 or voyage-finance-2)",
    )

    # =====================================================
    # RAG Configuration (PostgreSQL + pgvector)
    # =====================================================

    rag_postgres_dsn: str | None = Field(
        default=None,
        description="PostgreSQL connection string for RAG (e.g., postgresql://user:pass@host:5432/db)",
    )
    rag_postgres_host: str = Field(
        default="localhost",
        description="PostgreSQL host for RAG",
    )
    rag_postgres_port: int = Field(
        default=5432,
        description="PostgreSQL port for RAG",
    )
    rag_postgres_user: str = Field(
        default="vestry",
        description="PostgreSQL user for RAG",
    )
    rag_postgres_password: str = Field(
        default="vestry_password",
        description="PostgreSQL password for RAG",
    )
    rag_postgres_database: str = Field(
        default="vestry_rag",
        description="PostgreSQL database name for RAG",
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

    # =====================================================
    # LangFuse Configuration (Prompt Management)
    # =====================================================

    langfuse_environment: Literal["production", "staging", "latest"] = Field(
        default="production",
        description="LangFuse prompt label environment. "
        "'production' for stable prompts, 'staging' for testing, 'latest' for development.",
    )
    langfuse_cache_ttl: int = Field(
        default=300,
        description="Prompt cache TTL in seconds (default: 5 minutes)",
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

    @field_validator("default_base_currency")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        """Ensure currency code is uppercase and 3 characters."""
        v = v.upper().strip()
        if len(v) != 3:
            raise ValueError("Currency code must be 3 characters (e.g., USD, HKD)")
        return v

    # =====================================================
    # Computed Properties
    # =====================================================

    @property
    def is_llm_configured(self) -> bool:
        """Check if LLM is configured for the selected provider."""
        if self.llm_provider == "xai":
            return bool(self.xai_api_key or self.grok_api_key)
        elif self.llm_provider == "gemini":
            return bool(self.gemini_api_key)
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
    def is_firefly_configured(self) -> bool:
        """Check if Firefly III is configured."""
        return bool(self.firefly_api_token)

    @property
    def is_voyage_configured(self) -> bool:
        """Check if Voyage AI is configured for semantic routing."""
        return bool(self.voyage_api_key)

    @property
    def is_otel_configured(self) -> bool:
        """Check if OpenTelemetry is configured."""
        return bool(self.otel_exporter_otlp_endpoint)

    @property
    def rag_dsn(self) -> str:
        """Get PostgreSQL DSN for RAG, either from explicit DSN or composed from parts."""
        if self.rag_postgres_dsn:
            return self.rag_postgres_dsn
        return (
            f"postgresql://{self.rag_postgres_user}:{self.rag_postgres_password}"
            f"@{self.rag_postgres_host}:{self.rag_postgres_port}/{self.rag_postgres_database}"
        )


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


# =====================================================
# Type-safe Access Helpers
# =====================================================


def require_firefly_token() -> str:
    """
    Get Firefly III token, raising if not configured.

    Raises:
        ValueError: If FIREFLY_API_TOKEN is not set.
    """
    token = settings.firefly_api_token
    if not token:
        raise ValueError(
            "FIREFLY_API_TOKEN environment variable is required. "
            "Set it in config/.env.local or as an environment variable."
        )
    return token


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
