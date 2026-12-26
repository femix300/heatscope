import os

import pytest
from pydantic import ValidationError

from app.core.config import AppEnv, Settings
from tests.conftest import require_test_database_url


@pytest.mark.parametrize(
    "database_name",
    ["heatscope_test", "ci_test", "a_test"],
)
def test_test_database_guard_accepts_test_suffix(database_name: str) -> None:
    url = f"postgresql+asyncpg://heatscope:heatscope@localhost:5432/{database_name}"
    assert require_test_database_url(url) == url


@pytest.mark.parametrize(
    "database_name",
    ["latest", "heatscope", "test", "heatscope_test_backup", "_test", ""],
)
def test_test_database_guard_rejects_non_test_names(database_name: str) -> None:
    url = f"postgresql+asyncpg://heatscope:heatscope@localhost:5432/{database_name}"
    with pytest.raises(RuntimeError, match="does not end in _test"):
        require_test_database_url(url)


def test_test_database_guard_parses_the_url() -> None:
    # Query strings and credentials must not smuggle the suffix past the
    # check, and a path segment is not a database name.
    with pytest.raises(RuntimeError, match="does not end in _test"):
        require_test_database_url(
            "postgresql+asyncpg://heatscope:heatscope@localhost:5432/latest?sslmode=require"
        )
    with pytest.raises(RuntimeError, match="does not end in _test"):
        require_test_database_url(
            "postgresql+asyncpg://heatscope:heatscope@localhost:5432/nested/heatscope_test"
        )
    accepted = "postgresql+asyncpg://heatscope:heatscope@db:5432/heatscope_test?sslmode=require"
    assert require_test_database_url(accepted) == accepted


def test_settings_fixture_is_pinned(settings: Settings) -> None:
    # The values other tests hardcode assertions against. If a default or an
    # exported variable could move one of these, the suite would not be
    # hermetic; the conftest sanitisation plus explicit kwargs pin them.
    assert settings.app_env is AppEnv.TEST
    assert settings.api_v1_prefix == "/api/v1"
    assert settings.access_token_expire_minutes == 15
    assert settings.refresh_token_expire_days == 7
    assert settings.refresh_cookie_name == "heatscope_refresh"
    assert settings.cookie_secure is False
    assert settings.cookie_samesite.value == "lax"
    assert settings.jwt_issuer == "heatscope"
    assert settings.jwt_audience == "heatscope-api"
    assert settings.cors_allowed_origins == ["http://localhost:4200"]
    assert settings.rate_limit_enabled is True
    assert settings.rate_limit_login_ip_per_minute == 10
    assert settings.rate_limit_login_account_per_15_minutes == 5
    assert settings.rate_limit_register_per_hour == 10
    assert settings.rate_limit_refresh_per_hour == 30
    assert settings.request_body_limit_bytes == 1_048_576
    assert settings.trusted_proxy_count == 0
    assert settings.analysis_max_area_km2 == 2500
    assert settings.analysis_max_polygon_vertices == 1000
    assert settings.redis_url == "redis://localhost:6379/0"
    assert settings.celery_broker_url is None
    assert settings.database_echo_sql is False


def test_exported_variables_do_not_reach_settings_construction() -> None:
    # The autouse fixture removes every settings variable the shell exported,
    # so construction with only the required fields sees the defaults other
    # tests assert against. Running the suite with hostile exported values
    # is what proves the removal; this pins the resulting state.
    for name in (
        "ACCESS_TOKEN_EXPIRE_MINUTES",
        "REFRESH_TOKEN_EXPIRE_DAYS",
        "COOKIE_SECURE",
        "RATE_LIMIT_ENABLED",
        "CELERY_BROKER_URL",
        "CORS_ALLOWED_ORIGINS",
    ):
        assert name not in os.environ
    settings = Settings(
        _env_file=None,
        app_env=AppEnv.TEST,
        database_url="postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope",
        test_database_url=(
            "postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope_test"
        ),
        redis_url="redis://localhost:6379/0",
        jwt_secret_key="test-only-secret-key-with-enough-length-0123456789",
    )
    assert settings.access_token_expire_minutes == 15
    assert settings.refresh_token_expire_days == 7
    assert settings.cookie_secure is False
    assert settings.rate_limit_enabled is True
    assert settings.celery_broker_url is None


def test_test_environment_rejects_latest_database() -> None:
    with pytest.raises(ValidationError, match="ending in _test"):
        Settings(
            _env_file=None,
            app_env=AppEnv.TEST,
            database_url="postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope",
            test_database_url=("postgresql+asyncpg://heatscope:heatscope@localhost:5432/latest"),
            redis_url="redis://localhost:6379/0",
            jwt_secret_key="test-only-secret-key-with-enough-length-0123456789",
        )
