from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Agent Probation & Assurance Studio"
    api_v1_prefix: str = "/api/v1"
    environment: str = "development"

    database_url: str = "sqlite+aiosqlite:///./apas_dev.db"
    sync_database_url: str = "sqlite:///./apas_dev.db"
    redis_url: str = "redis://localhost:6379/0"

    secret_key: str = "dev-only-change-in-production-32-bytes-minimum"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 120
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"

    execution_inline_fallback: bool = True
    default_scenario_timeout_seconds: int = 60
    default_max_concurrency: int = 3

    llm_provider: str = "mock"
    llm_model: str = "mock-rubric-judge-v1"
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"

    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
