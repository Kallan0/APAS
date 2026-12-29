from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_DEFAULT_SECRET_KEY = "dev-only-change-in-production-32-bytes-minimum"
STRICT_ENVIRONMENTS = frozenset({"staging", "production", "prod"})


def _resolve_env_files() -> tuple[str, ...]:
    """Load repo-root .env first, with optional apps/api/.env and cwd .env overrides."""
    resolved = Path(__file__).resolve()
    candidates: list[Path] = []
    if len(resolved.parents) > 4:
        candidates.append(resolved.parents[4] / ".env")
    if len(resolved.parents) > 2:
        candidates.append(resolved.parents[2] / ".env")
    candidates.append(Path(".env"))

    seen: set[Path] = set()
    ordered: list[str] = []
    for path in candidates:
        key = path.resolve()
        if key not in seen:
            seen.add(key)
            ordered.append(str(path))
    return tuple(ordered)


class InsecureConfigurationError(ValueError):
    """Raised when unsafe development defaults are used in staging or production."""


def is_strict_environment(environment: str) -> bool:
    return environment.strip().lower() in STRICT_ENVIRONMENTS


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_resolve_env_files(),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Agent Probation & Assurance Studio"
    api_v1_prefix: str = "/api/v1"
    environment: str = "development"

    database_url: str = "sqlite+aiosqlite:///./apas_dev.db"
    sync_database_url: str = "sqlite:///./apas_dev.db"
    redis_url: str = "redis://localhost:6379/0"

    secret_key: str = DEV_DEFAULT_SECRET_KEY
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 120
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    auth_rate_limit_per_minute: int = 20

    execution_inline_fallback: bool = True
    default_scenario_timeout_seconds: int = 60
    default_max_concurrency: int = 3

    llm_provider: str = "mock"
    llm_model: str = "mock-rubric-judge-v1"
    llm_judge_min_interval_seconds: float = 0.5
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"

    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]
    allowed_internal_agent_hosts: list[str] = []

    @model_validator(mode="after")
    def _enforce_runtime_security(self) -> "Settings":
        validate_runtime_security(self)
        return self


def validate_runtime_security(settings: Settings) -> None:
    """Reject insecure dev defaults when running in staging or production."""
    if not is_strict_environment(settings.environment):
        return

    env = settings.environment.strip().lower()
    if (
        settings.secret_key == DEV_DEFAULT_SECRET_KEY
        or "dev-only" in settings.secret_key.lower()
        or len(settings.secret_key) < 32
    ):
        raise InsecureConfigurationError(
            f"SECRET_KEY must be a non-default secret of at least 32 characters in {env}."
        )
    if not settings.cookie_secure:
        raise InsecureConfigurationError(
            f"COOKIE_SECURE must be true in {env} to protect session cookies."
        )
    if any(origin.strip() == "*" for origin in settings.cors_origins):
        raise InsecureConfigurationError(
            f"CORS_ORIGINS cannot contain wildcard '*' when credentials are enabled in {env}."
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
