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


@pytest.mark.parametrize(
    "database_url",
    [
        "postgres://heatscope:secret@db.example.com:5432/heatscope",
        "postgresql://heatscope:secret@db.example.com:5432/heatscope",
        "postgresql+asyncpg://heatscope:secret@db.example.com:5432/heatscope",
    ],
)
def test_managed_postgres_urls_are_normalised_to_asyncpg(database_url: str) -> None:
    settings = make_settings(database_url=database_url)
    assert settings.database_url == (
        "postgresql+asyncpg://heatscope:secret@db.example.com:5432/heatscope"
    )


def test_non_postgres_database_url_is_rejected() -> None:
    with pytest.raises(ValidationError, match="database URLs"):
        make_settings(database_url="mysql://heatscope:secret@localhost/heatscope")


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
    assert settings.rate_limit_analysis_submit_per_hour == 20
    assert settings.rate_limit_monitoring_evaluate_per_hour == 20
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


@pytest.mark.parametrize("algorithm", ["HS384", "HS512", "RS256", "none", "hs256"])
def test_jwt_algorithm_is_pinned_to_hs256(algorithm: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(jwt_algorithm=algorithm)
    assert make_settings(jwt_algorithm="HS256").jwt_algorithm == "HS256"


@pytest.mark.parametrize(
    "secret",
    [
        "a" * 32,
        "ab" * 16,
        "abc123" * 6,
        "passwordpasswordpasswordpassword",
    ],
)
def test_low_entropy_jwt_secret_is_rejected(secret: str) -> None:
    with pytest.raises(ValidationError, match="entropy"):
        make_settings(jwt_secret_key=secret)


def test_generated_and_placeholder_jwt_secrets_pass_in_development() -> None:
    # A token_urlsafe(48)-shaped value and the .env.example placeholder: the
    # placeholder keeps local development working and is rejected only in
    # production (covered above).
    # Built at runtime so the fixture value is not a literal secret shape.
    make_settings(jwt_secret_key="".join(chr(code) for code in range(33, 79)))
    make_settings(jwt_secret_key="replace-with-a-generated-secret-value")


@pytest.mark.parametrize(
    "marker_secret",
    [
        "replace-with-a-generated-secret-value",
        "this-is-a-placeholder-secret-value-0123456789",
        "changeme-changeme-changeme-0123456789abcd",
    ],
)
def test_production_rejects_placeholder_jwt_secret_variants(marker_secret: str) -> None:
    with pytest.raises(ValidationError, match="placeholder"):
        make_settings(
            app_env=AppEnv.PRODUCTION,
            cookie_secure=True,
            jwt_secret_key=marker_secret,
        )


def test_token_lifetime_ceilings_are_the_canonical_values() -> None:
    assert make_settings(access_token_expire_minutes=15).access_token_expire_minutes == 15
    assert make_settings(access_token_expire_minutes=5).access_token_expire_minutes == 5
    with pytest.raises(ValidationError):
        make_settings(access_token_expire_minutes=16)
    assert make_settings(refresh_token_expire_days=7).refresh_token_expire_days == 7
    assert make_settings(refresh_token_expire_days=1).refresh_token_expire_days == 1
    with pytest.raises(ValidationError):
        make_settings(refresh_token_expire_days=8)


def test_password_min_length_is_fixed_at_twelve() -> None:
    assert make_settings().password_min_length == 12
    assert make_settings(password_min_length=12).password_min_length == 12
    for value in (8, 11, 13, 16, 128):
        with pytest.raises(ValidationError):
            make_settings(password_min_length=value)
    # Env files deliver strings; the pinned value must still coerce.
    assert make_settings(password_min_length="12").password_min_length == 12


def test_register_schema_uses_the_same_password_minimum() -> None:
    from app.core.config import PASSWORD_MIN_LENGTH
    from app.modules.auth.schemas import RegisterRequest

    assert PASSWORD_MIN_LENGTH == make_settings().password_min_length == 12
    with pytest.raises(ValidationError):
        RegisterRequest(email="ada@example.com", password="x" * 11)
    RegisterRequest(email="ada@example.com", password="x" * 12)


@pytest.mark.parametrize(
    "overrides",
    [
        {"analysis_max_date_range_days": 93},
        {"analysis_max_grid_cells": 10001},
        {"analysis_max_area_km2": 2501},
        {"analysis_max_polygon_vertices": 1001},
        {"analysis_min_resolution_meters": 99},
        {"analysis_max_resolution_meters": 1001},
        {"heat_threshold_very_high_c": float("inf")},
        {"open_meteo_base_url": "https://"},
        {"open_meteo_timeout_seconds": 61},
        {"open_meteo_max_retries": 6},
    ],
)
def test_canonical_limits_cannot_be_loosened_by_config(
    overrides: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**overrides)


def test_soft_time_limit_must_cover_worst_case_provider_fetch() -> None:
    # Defaults: (3 + 1) * 30s + backoff + 120s margin fits under 540s.
    make_settings()
    with pytest.raises(ValidationError, match="SOFT_TIME_LIMIT"):
        make_settings(celery_task_soft_time_limit_seconds=200)
    with pytest.raises(ValidationError, match="SOFT_TIME_LIMIT"):
        make_settings(
            open_meteo_timeout_seconds=60,
            open_meteo_max_retries=5,
            celery_task_soft_time_limit_seconds=490,
            celery_task_time_limit_seconds=900,
        )


def test_concurrent_analysis_limit_bounds() -> None:
    assert make_settings().analysis_max_concurrent_per_user == 3
    assert make_settings(analysis_max_concurrent_per_user=1).analysis_max_concurrent_per_user == 1
    assert make_settings(analysis_max_concurrent_per_user=10).analysis_max_concurrent_per_user == 10
    for value in (0, 11):
        with pytest.raises(ValidationError):
            make_settings(analysis_max_concurrent_per_user=value)


def test_monitoring_config_defaults_and_bounds() -> None:
    settings = make_settings()
    assert settings.monitoring_evaluation_interval_minutes == 60
    assert settings.monitoring_evaluation_batch_size == 50
    assert settings.monitoring_max_active_rules_per_user == 20
    assert settings.alert_cooldown_minutes == 360
    # Bounds are ceilings as well as floors: config cannot loosen them.
    make_settings(monitoring_evaluation_interval_minutes=5)
    make_settings(monitoring_evaluation_interval_minutes=10080)
    make_settings(alert_cooldown_minutes=10080)
    make_settings(rate_limit_monitoring_evaluate_per_hour=1000)
    for overrides in (
        {"monitoring_evaluation_interval_minutes": 4},
        {"monitoring_evaluation_interval_minutes": 10081},
        {"monitoring_evaluation_batch_size": 0},
        {"monitoring_evaluation_batch_size": 51},
        {"monitoring_max_active_rules_per_user": 0},
        {"monitoring_max_active_rules_per_user": 21},
        {"alert_cooldown_minutes": -1},
        {"alert_cooldown_minutes": 10081},
        {"rate_limit_monitoring_evaluate_per_hour": 0},
        {"rate_limit_monitoring_evaluate_per_hour": 1001},
    ):
        with pytest.raises(ValidationError):
            make_settings(**overrides)


def test_api_keys_config_defaults_and_bounds() -> None:
    assert make_settings().api_keys_max_active_per_user == 10
    assert make_settings(api_keys_max_active_per_user=1).api_keys_max_active_per_user == 1
    assert make_settings(api_keys_max_active_per_user=50).api_keys_max_active_per_user == 50
    for value in (0, 51):
        with pytest.raises(ValidationError):
            make_settings(api_keys_max_active_per_user=value)
