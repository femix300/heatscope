import pytest
from pydantic import ValidationError

from app.core.config import AppEnv, CookieSameSite, LogLevel, Settings

BASE_VALUES = {
    "app_env": AppEnv.DEVELOPMENT,
    "database_url": "postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope",
    "redis_url": "redis://localhost:6379/0",
    "jwt_secret_key": "test-only-secret-key-with-enough-length-0123456789",
}


def make_settings(**overrides: object) -> Settings:
    # _env_file=None keeps unit tests hermetic against a developer .env.
    return Settings(_env_file=None, **{**BASE_VALUES, **overrides})  # type: ignore[arg-type]


def test_celery_urls_default_to_redis_url() -> None:
    settings = make_settings()
    assert settings.effective_celery_broker_url == settings.redis_url
    assert settings.effective_celery_result_backend == settings.redis_url


def test_cors_origins_are_parsed_from_comma_separated_value() -> None:
    settings = make_settings(cors_allowed_origins="http://localhost:4200, https://example.com")
    assert settings.cors_allowed_origins == ["http://localhost:4200", "https://example.com"]


def test_wildcard_cors_origin_is_rejected() -> None:
    with pytest.raises(ValidationError, match="wildcard"):
        make_settings(cors_allowed_origins=["*"])


def test_short_jwt_secret_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(jwt_secret_key="too-short")


def test_samesite_none_without_secure_cookie_is_rejected() -> None:
    with pytest.raises(ValidationError, match="COOKIE_SAMESITE"):
        make_settings(cookie_samesite=CookieSameSite.NONE, cookie_secure=False)


def test_celery_soft_limit_must_be_below_hard_limit() -> None:
    with pytest.raises(ValidationError, match="SOFT_TIME_LIMIT"):
        make_settings(
            celery_task_time_limit_seconds=300,
            celery_task_soft_time_limit_seconds=300,
        )


def test_heat_thresholds_must_be_increasing() -> None:
    with pytest.raises(ValidationError, match="heat thresholds"):
        make_settings(heat_threshold_moderate_c=34.0, heat_threshold_high_c=33.0)


def test_s3_backend_requires_bucket_and_credentials() -> None:
    with pytest.raises(ValidationError, match="STORAGE_BACKEND=s3"):
        make_settings(storage_backend="s3")


def test_email_enabled_requires_sender_and_api_key() -> None:
    with pytest.raises(ValidationError, match="EMAIL_ENABLED"):
        make_settings(email_enabled=True)


def test_production_requires_secure_cookies() -> None:
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        make_settings(app_env=AppEnv.PRODUCTION, cookie_secure=False)


def test_production_rejects_debug_logging() -> None:
    with pytest.raises(ValidationError, match="LOG_LEVEL"):
        make_settings(
            app_env=AppEnv.PRODUCTION,
            cookie_secure=True,
            log_level=LogLevel.DEBUG,
        )


def test_production_rejects_placeholder_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="placeholder"):
        make_settings(
            app_env=AppEnv.PRODUCTION,
            cookie_secure=True,
            jwt_secret_key="replace-with-a-generated-secret-value",
        )


def test_test_environment_requires_separate_test_database() -> None:
    with pytest.raises(ValidationError, match="TEST_DATABASE_URL"):
        make_settings(app_env=AppEnv.TEST, test_database_url=None)


def test_rate_limit_defaults_match_security_doc() -> None:
    settings = make_settings()
    assert settings.rate_limit_default_per_minute == 300
    assert settings.rate_limit_unauthenticated_per_minute == 60
    assert settings.rate_limit_login_ip_per_minute == 10
    assert settings.rate_limit_login_account_per_15_minutes == 5
    assert settings.rate_limit_register_per_hour == 10
    assert settings.rate_limit_refresh_per_hour == 30
    assert settings.rate_limit_redis_timeout_seconds == 1.0


def test_legacy_auth_rate_limit_env_name_still_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RATE_LIMIT_LOGIN_IP_PER_MINUTE", raising=False)
    monkeypatch.setenv("RATE_LIMIT_AUTH_PER_MINUTE", "7")
    assert make_settings().rate_limit_login_ip_per_minute == 7
    # The new name wins when both are set.
    monkeypatch.setenv("RATE_LIMIT_LOGIN_IP_PER_MINUTE", "9")
    assert make_settings().rate_limit_login_ip_per_minute == 9
