"""
Centralized Configuration for Vestry.
"""
import os
from functools import lru_cache
from pydantic import BaseModel, Field

class Settings(BaseModel):
    # LLM Configuration
    google_api_key: str | None = Field(default_factory=lambda: os.getenv("GOOGLE_API_KEY"))
    gemini_model: str = Field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-2.0-flash"))
    grok_api_key: str | None = Field(default_factory=lambda: os.getenv("GROK_API_KEY"))
    grok_base_url: str = Field(default_factory=lambda: os.getenv("GROK_BASE_URL", "https://api.grok.com/openai/v1"))
    grok_model: str = Field(default_factory=lambda: os.getenv("GROK_MODEL", "grok-beta"))

    # Market Data Configuration
    tavily_api_key: str | None = Field(default_factory=lambda: os.getenv("TAVILY_API_KEY"))
    tavily_base_url: str = Field(default_factory=lambda: os.getenv("TAVILY_BASE_URL", "https://api.tavily.com/search"))

    # Quant Configuration
    default_base_currency: str = "HKD"
    default_rates: dict[str, float] = Field(default_factory=lambda: {
        "HKD": 1.0, 
        "USD": 7.8, 
        "JPY": 0.051,  # Approx
        "CNY": 1.08
    })

@lru_cache
def get_settings() -> Settings:
    return Settings()

settings = get_settings()


