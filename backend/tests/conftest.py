import os
from urllib.parse import unquote, urlparse

# The one exported value the suite honours: where the integration database
# lives. It is stashed under a name Settings does not read, and the
# integration fixtures refuse it unless it names a *_test database.
_EXPORTED_TEST_DATABASE_URL = next(
    (value for name, value in os.environ.items() if name.upper() == "TEST_DATABASE_URL"),
    None,
)
if _EXPORTED_TEST_DATABASE_URL:
    os.environ["HEATSCOPE_EXPORTED_TEST_DATABASE_URL"] = _EXPORTED_TEST_DATABASE_URL
# A developer .env must not reach import-time Settings() construction (the
# Celery app builds one at import), so point the env file at nothing.
os.environ["HEATSCOPE_ENV_FILE"] = "/nonexistent/heatscope-tests.env"

from app.core.config import (  # noqa: E402
    AppEnv,
    CookieSameSite,
    LogLevel,
    Settings,
    StorageBackend,
    WeatherProviderName,
)

_SETTINGS_ENV_NAMES = frozenset(
    {name.upper() for name in Settings.model_fields} | {"RATE_LIMIT_AUTH_PER_MINUTE"}
)

_PINNED_ENV = {
    "APP_ENV": "test",
    "DATABASE_URL": "postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope",
    "TEST_DATABASE_URL": ("postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope_test"),
    "REDIS_URL": "redis://localhost:6379/0",
    "JWT_SECRET_KEY": "test-only-secret-key-with-enough-length-0123456789",
}


def _sanitise_environment() -> None:
    # Settings matching is case-insensitive, so lowercase spellings count too.
    for name in list(os.environ):
        if name.upper() in _SETTINGS_ENV_NAMES:
            del os.environ[name]
    os.environ.update(_PINNED_ENV)


# Runs before any test module imports the app, so exported variables such as
# ACCESS_TOKEN_EXPIRE_MINUTES or RATE_LIMIT_ENABLED cannot change behaviour
# or break collection.
_sanitise_environment()

import pytest  # noqa: E402


def require_test_database_url(url: str) -> str:
    """Return url only if it names a *_test database.

    Parsed, not substring-matched: a database named "latest" contains
    "test" and must still never be truncated.
    """
    database_name = unquote(urlparse(url).path).lstrip("/")
    if "/" in database_name or not database_name.endswith("_test") or database_name == "_test":
        raise RuntimeError(
            "Refusing to run integration tests against a database whose name "
            f"does not end in _test: {database_name or '(none)'}"
        )
    return url


@pytest.fixture(autouse=True)
def _hermetic_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # Belt and braces for Settings constructed inside a test: no exported
    # variable survives, and the required ones hold pinned test values.
    for name in list(os.environ):
        if name.upper() in _SETTINGS_ENV_NAMES:
            monkeypatch.delenv(name, raising=False)
    for name, value in _PINNED_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HEATSCOPE_ENV_FILE", "/nonexistent/heatscope-tests.env")


@pytest.fixture
def settings() -> Settings:
    # Every field pinned explicitly, so neither the environment nor a future
    # default change silently alters what a test asserts.
    return Settings(
        _env_file=None,
        app_env=AppEnv.TEST,
        app_name="heatscope",
        host="0.0.0.0",
        port=8000,
        api_v1_prefix="/api/v1",
        request_body_limit_bytes=1_048_576,
        trusted_proxy_count=0,
        database_url="postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope",
        test_database_url=(
            "postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope_test"
        ),
        database_pool_size=5,
        database_max_overflow=10,
        database_pool_timeout_seconds=30,
        database_echo_sql=False,
        redis_url="redis://localhost:6379/0",
        celery_broker_url=None,
        celery_result_backend=None,
        celery_task_time_limit_seconds=600,
        celery_task_soft_time_limit_seconds=540,
        celery_worker_concurrency=2,
        analysis_max_retries=3,
        monitoring_evaluation_interval_minutes=60,
        api_keys_max_active_per_user=10,
        alert_cooldown_minutes=360,
        jwt_secret_key="test-only-secret-key-with-enough-length-0123456789",
        jwt_algorithm="HS256",
        jwt_issuer="heatscope",
        jwt_audience="heatscope-api",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        refresh_cookie_name="heatscope_refresh",
        cookie_secure=False,
        cookie_samesite=CookieSameSite.LAX,
        cookie_domain=None,
        password_min_length=12,
        cors_allowed_origins=["http://localhost:4200"],
        cors_allow_credentials=True,
        rate_limit_enabled=True,
        rate_limit_default_per_minute=300,
        rate_limit_unauthenticated_per_minute=60,
        rate_limit_login_ip_per_minute=10,
        rate_limit_login_account_per_15_minutes=5,
        rate_limit_register_per_hour=10,
        rate_limit_refresh_per_hour=30,
        rate_limit_analysis_submit_per_hour=20,
        rate_limit_redis_timeout_seconds=1.0,
        analysis_max_area_km2=2500,
        analysis_max_polygon_vertices=1000,
        analysis_max_date_range_days=92,
        analysis_min_resolution_meters=100,
        analysis_max_resolution_meters=1000,
        analysis_max_grid_cells=10000,
        analysis_max_concurrent_per_user=3,
        heat_threshold_moderate_c=30.0,
        heat_threshold_high_c=33.0,
        heat_threshold_very_high_c=36.0,
        weather_provider=WeatherProviderName.HYBRID,
        open_meteo_base_url="https://archive-api.open-meteo.com",
        open_meteo_timeout_seconds=30,
        open_meteo_max_retries=3,
        open_meteo_archive_lag_days=6,
        weather_cache_ttl_seconds=7_776_000,
        synthetic_data_seed=42,
        synthetic_data_version=1,
        storage_backend=StorageBackend.LOCAL,
        storage_local_path="./storage",
        s3_bucket=None,
        s3_endpoint_url=None,
        s3_region=None,
        s3_access_key_id=None,
        s3_secret_access_key=None,
        export_max_rows=100000,
        email_enabled=False,
        email_from_address=None,
        email_provider_api_key=None,
        log_level=LogLevel.INFO,
        log_format=None,
        request_id_header="X-Request-Id",
        slow_request_threshold_ms=500,
    )
