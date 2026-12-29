from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import (
    DEV_DEFAULT_SECRET_KEY,
    InsecureConfigurationError,
    Settings,
    _resolve_env_files,
    validate_runtime_security,
)
from app.main import app, lifespan
from scripts import seed_dev


def test_production_rejects_default_secret_key() -> None:
    with pytest.raises(ValidationError, match="SECRET_KEY must be a non-default secret"):
        Settings(
            environment="production",
            secret_key=DEV_DEFAULT_SECRET_KEY,
            cookie_secure=True,
            cors_origins=["https://apas.example.com"],
        )


def test_production_rejects_short_secret_key() -> None:
    with pytest.raises(ValidationError, match="at least 32 characters"):
        Settings(
            environment="production",
            secret_key="too-short-secret",
            cookie_secure=True,
            cors_origins=["https://apas.example.com"],
        )


def test_staging_rejects_insecure_cookie() -> None:
    with pytest.raises(ValidationError, match="COOKIE_SECURE must be true"):
        Settings(
            environment="staging",
            secret_key="a" * 40,
            cookie_secure=False,
            cors_origins=["https://apas-staging.example.com"],
        )


def test_production_rejects_wildcard_cors() -> None:
    with pytest.raises(ValidationError, match="wildcard"):
        Settings(
            environment="production",
            secret_key="b" * 40,
            cookie_secure=True,
            cors_origins=["*"],
        )


def test_production_accepts_hardened_settings() -> None:
    cfg = Settings(
        environment="production",
        secret_key="s" * 48,
        cookie_secure=True,
        cors_origins=["https://apas.example.com"],
    )
    validate_runtime_security(cfg)
    assert cfg.environment == "production"


@pytest.mark.asyncio
async def test_lifespan_rejects_insecure_runtime_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    insecure = Settings.model_construct(
        environment="production",
        secret_key=DEV_DEFAULT_SECRET_KEY,
        cookie_secure=False,
        cors_origins=["*"],
        database_url="sqlite+aiosqlite:///:memory:",
    )
    monkeypatch.setattr("app.main.get_settings", lambda: insecure)

    with pytest.raises(InsecureConfigurationError):
        async with lifespan(app):
            pass


@pytest.mark.asyncio
async def test_seed_dev_refuses_production_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    prod_like = Settings.model_construct(environment="production")
    monkeypatch.setattr(seed_dev, "get_settings", lambda: prod_like)

    with pytest.raises(RuntimeError, match="Refusing to run seed_dev.py"):
        await seed_dev.main()


def test_resolve_env_files_includes_repo_root() -> None:
    env_files = [Path(p).resolve() for p in _resolve_env_files()]
    repo_root_env = Path(__file__).resolve().parents[3] / ".env"
    assert env_files[0] == repo_root_env
