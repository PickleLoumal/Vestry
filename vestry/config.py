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

from pydantic import Field, field_validator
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
        api_key = settings.google_api_key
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
    # LLM Configuration
    # =====================================================

    google_api_key: str | None = Field(
        default=None,
        description="Google AI (Gemini) API key",
    )
    gemini_model: str = Field(
        default="gemini-2.0-flash",
        description="Gemini model name",
    )

    grok_api_key: str | None = Field(
        default=None,
        description="Grok (xAI) API key",
    )
    grok_base_url: str = Field(
        default="https://api.x.ai/v1",
        description="Grok API base URL",
    )
    grok_model: str = Field(
        default="grok-beta",
        description="Grok model name",
    )

    # =====================================================
    # Market Data Configuration
    # =====================================================

    tavily_api_key: str | None = Field(
        default=None,
        description="Tavily search API key",
    )
    tavily_base_url: str = Field(
        default="https://api.tavily.com/search",
        description="Tavily API base URL",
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
        """Check if at least one LLM provider is configured."""
        return bool(self.google_api_key or self.grok_api_key)

    @property
    def is_search_configured(self) -> bool:
        """Check if search API is configured."""
        return bool(self.tavily_api_key)

    @property
    def is_firefly_configured(self) -> bool:
        """Check if Firefly III is configured."""
        return bool(self.firefly_api_token)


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


def require_google_api_key() -> str:
    """
    Get Google API key, raising if not configured.

    Raises:
        ValueError: If GOOGLE_API_KEY is not set.
    """
    key = settings.google_api_key
    if not key:
        raise ValueError(
            "GOOGLE_API_KEY environment variable is required. "
            "Set it in config/.env.local or as an environment variable."
        )
    return key


def require_tavily_api_key() -> str:
    """
    Get Tavily API key, raising if not configured.

    Raises:
        ValueError: If TAVILY_API_KEY is not set.
    """
    key = settings.tavily_api_key
    if not key:
        raise ValueError(
            "TAVILY_API_KEY environment variable is required. "
            "Set it in config/.env.local or as an environment variable."
        )
    return key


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
