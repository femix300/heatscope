import math
import os
from collections import Counter
from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Literal, Self
from urllib.parse import unquote, urlparse

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class AppEnv(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class LogFormat(StrEnum):
    JSON = "json"
    CONSOLE = "console"


class CookieSameSite(StrEnum):
    LAX = "lax"
    STRICT = "strict"
    NONE = "none"


class WeatherProviderName(StrEnum):
    OPEN_METEO = "open_meteo"
    SYNTHETIC = "synthetic"
    HYBRID = "hybrid"


class StorageBackend(StrEnum):
    LOCAL = "local"
    S3 = "s3"


# Canonical password length bounds (docs/SECURITY.md). The schema, the
# service, and the settings field all read these, so the minimum cannot
# drift between layers again.
PASSWORD_MIN_LENGTH: Literal[12] = 12
PASSWORD_MAX_LENGTH = 128


def _env_file_path() -> str:
    configured = os.environ.get("HEATSCOPE_ENV_FILE")
    if configured:
        return configured
    # Local runs start from backend/ while .env lives at the repository root.
    return ".env" if os.path.exists(".env") else "../.env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_env_file_path(),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    app_env: AppEnv
    app_name: str = "heatscope"
    host: str = "0.0.0.0"
    port: int = Field(default=8000, ge=1, le=65535)
    api_v1_prefix: str = "/api/v1"
    request_body_limit_bytes: int = Field(default=1_048_576, ge=1024)
    trusted_proxy_count: int = Field(default=0, ge=0, le=10)

    database_url: str
    test_database_url: str | None = None
    database_pool_size: int = Field(default=5, ge=1, le=50)
    database_max_overflow: int = Field(default=10, ge=0, le=50)
    database_pool_timeout_seconds: int = Field(default=30, ge=1, le=300)
    database_echo_sql: bool = False

    redis_url: str
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None
    celery_task_time_limit_seconds: int = Field(default=600, ge=10)
    celery_task_soft_time_limit_seconds: int = Field(default=540, ge=5)
    celery_worker_concurrency: int = Field(default=2, ge=1, le=32)
    analysis_max_retries: int = Field(default=3, ge=0, le=10)
    monitoring_evaluation_interval_minutes: int = Field(default=60, ge=5, le=10080)
    monitoring_evaluation_batch_size: int = Field(default=50, ge=1, le=50)
    monitoring_max_active_rules_per_user: int = Field(default=20, ge=1, le=20)
    # Ceiling is canonical like the monitoring cap: config may lower the
    # number of live credentials per account, never raise it past 50.
    api_keys_max_active_per_user: int = Field(default=10, ge=1, le=50)
    alert_cooldown_minutes: int = Field(default=360, ge=0, le=10080)

    jwt_secret_key: str = Field(min_length=32)
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_issuer: str = "heatscope"
    jwt_audience: str = "heatscope-api"
    # Ceilings are the canonical lifetimes in docs/SECURITY.md, not just
    # defaults: a deployment may shorten them, never lengthen them.
    access_token_expire_minutes: int = Field(default=15, ge=1, le=15)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=7)
    refresh_cookie_name: str = "heatscope_refresh"
    cookie_secure: bool = False
    cookie_samesite: CookieSameSite = CookieSameSite.LAX
    cookie_domain: str | None = None
    # ge == le pins the canonical value while still coercing the env string.
    password_min_length: int = Field(
        default=PASSWORD_MIN_LENGTH, ge=PASSWORD_MIN_LENGTH, le=PASSWORD_MIN_LENGTH
    )

    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:4200"]
    )
    cors_allow_credentials: bool = True

    rate_limit_enabled: bool = True
    # General buckets: authenticated per user, unauthenticated per IP.
    rate_limit_default_per_minute: int = Field(default=300, ge=1)
    rate_limit_unauthenticated_per_minute: int = Field(default=60, ge=1)
    # Login and register are separate buckets so register spam from a shared
    # NAT cannot lock out logins, and vice versa. The login IP setting keeps
    # the old RATE_LIMIT_AUTH_PER_MINUTE name as an alias so existing
    # deployments keep their configured value instead of silently resetting.
    rate_limit_login_ip_per_minute: int = Field(
        default=10,
        ge=1,
        validation_alias=AliasChoices(
            "rate_limit_login_ip_per_minute", "rate_limit_auth_per_minute"
        ),
    )
    rate_limit_login_account_per_15_minutes: int = Field(default=5, ge=1)
    rate_limit_register_per_hour: int = Field(default=10, ge=1)
    rate_limit_refresh_per_hour: int = Field(default=30, ge=1)
    rate_limit_analysis_submit_per_hour: int = Field(default=20, ge=1)
    rate_limit_monitoring_evaluate_per_hour: int = Field(default=20, ge=1, le=1000)
    # Bounds both connecting to Redis and waiting on a reply, so a stalled
    # Redis cannot hang an auth request.
    rate_limit_redis_timeout_seconds: float = Field(default=1.0, gt=0, le=10)

    # Canonical limits can be tightened by config, never loosened: they are
    # product and worker-protection decisions, not deployment tweaks.
    analysis_max_area_km2: float = Field(default=2500, gt=0, le=2500)
    analysis_max_polygon_vertices: int = Field(default=1000, ge=4, le=1000)
    analysis_max_date_range_days: int = Field(default=92, ge=1, le=92)
    analysis_min_resolution_meters: int = Field(default=100, ge=100, le=1000)
    analysis_max_resolution_meters: int = Field(default=1000, ge=100, le=1000)
    analysis_max_grid_cells: int = Field(default=10000, ge=1, le=10000)
    analysis_max_concurrent_per_user: int = Field(default=3, ge=1, le=10)
    heat_threshold_moderate_c: float = Field(default=30.0, ge=-50, le=70, allow_inf_nan=False)
    heat_threshold_high_c: float = Field(default=33.0, ge=-50, le=70, allow_inf_nan=False)
    heat_threshold_very_high_c: float = Field(default=36.0, ge=-50, le=70, allow_inf_nan=False)

    weather_provider: WeatherProviderName = WeatherProviderName.HYBRID
    open_meteo_base_url: str = "https://archive-api.open-meteo.com"
    open_meteo_timeout_seconds: int = Field(default=30, ge=1, le=60)
    open_meteo_max_retries: int = Field(default=3, ge=0, le=5)
    # Verified live 2026-12-28: ERA5 was complete through six days before
    # that date, so a real/hybrid end date inside the lag is rejected at
    # submission instead of failing in the worker as incomplete data.
    open_meteo_archive_lag_days: int = Field(default=6, ge=0, le=30)
    # Historical archive data is immutable once published; 90 days is a
    # storage bound, not a freshness requirement.
    weather_cache_ttl_seconds: int = Field(default=7_776_000, ge=60, le=31_536_000)
    synthetic_data_seed: int = 42
    synthetic_data_version: int = Field(default=1, ge=1)

    storage_backend: StorageBackend = StorageBackend.LOCAL
    storage_local_path: str = "./storage"
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    s3_region: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    export_max_rows: int = Field(default=100000, ge=1)

    email_enabled: bool = False
    email_from_address: str | None = None
    email_provider_api_key: str | None = None

    log_level: LogLevel = LogLevel.INFO
    log_format: LogFormat | None = None
    request_id_header: str = "X-Request-Id"
    slow_request_threshold_ms: int = Field(default=500, ge=1)

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret_entropy(cls, value: str) -> str:
        # Length alone accepts "a" * 32. Require enough distinct characters
        # and per-character entropy that a generated secret passes easily
        # and a typed or repeated one does not; the .env.example placeholder
        # still passes in development and is rejected in production below.
        counts = Counter(value)
        entropy = -sum(
            (count / len(value)) * math.log2(count / len(value)) for count in counts.values()
        )
        if len(counts) < 16 or entropy < 3.5:
            raise ValueError(
                "JWT_SECRET_KEY has too little entropy; generate one with "
                'python3 -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        return value

    @field_validator("database_url", "test_database_url")
    @classmethod
    def validate_database_url(cls, value: str | None) -> str | None:
        if value is None:
            return value
        # Managed Postgres providers commonly inject postgres:// or
        # postgresql:// URLs. Normalise those to the async driver this app
        # uses instead of forcing operators to rewrite provider secrets.
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+asyncpg://" + value.removeprefix(prefix)
        if not value.startswith("postgresql+asyncpg://"):
            raise ValueError("database URLs must use postgres, postgresql, or postgresql+asyncpg")
        return value

    @field_validator("redis_url", "celery_broker_url", "celery_result_backend")
    @classmethod
    def validate_redis_url(cls, value: str | None) -> str | None:
        if value is not None and urlparse(value).scheme not in {"redis", "rediss"}:
            raise ValueError("Redis URLs must use the redis or rediss scheme")
        return value

    @field_validator("open_meteo_base_url", "s3_endpoint_url")
    @classmethod
    def validate_https_url(cls, value: str | None) -> str | None:
        if value is not None:
            parsed = urlparse(value)
            if parsed.scheme != "https" or not parsed.hostname:
                raise ValueError("external service base URLs must be https with a host")
            if parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError("external service base URLs must not carry credentials or query")
        return value

    @property
    def is_production(self) -> bool:
        return self.app_env is AppEnv.PRODUCTION

    @property
    def effective_celery_broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def effective_celery_result_backend(self) -> str:
        return self.celery_result_backend or self.redis_url

    @property
    def effective_log_format(self) -> LogFormat:
        if self.log_format is not None:
            return self.log_format
        return LogFormat.JSON if self.is_production else LogFormat.CONSOLE

    @model_validator(mode="after")
    def validate_cross_field_rules(self) -> Self:
        if "*" in self.cors_allowed_origins:
            raise ValueError("CORS_ALLOWED_ORIGINS must not contain a wildcard origin")
        if self.cookie_samesite is CookieSameSite.NONE and not self.cookie_secure:
            raise ValueError("COOKIE_SAMESITE=none requires COOKIE_SECURE=true")
        if self.celery_task_soft_time_limit_seconds >= self.celery_task_time_limit_seconds:
            raise ValueError("CELERY_TASK_SOFT_TIME_LIMIT_SECONDS must be below the hard limit")
        # The soft limit must leave room for a worst-case provider fetch
        # (every attempt timing out, plus the provider's retry backoff)
        # and for gridding/persisting either side of it; otherwise healthy
        # analyses are killed mid-fetch by configuration, not by failure.
        provider_backoff_seconds = sum(
            min(0.5 * 2**attempt, 8.0) for attempt in range(self.open_meteo_max_retries)
        )
        worst_case_fetch_seconds = (
            self.open_meteo_max_retries + 1
        ) * self.open_meteo_timeout_seconds + provider_backoff_seconds
        if self.celery_task_soft_time_limit_seconds <= worst_case_fetch_seconds + 120:
            raise ValueError(
                "CELERY_TASK_SOFT_TIME_LIMIT_SECONDS must exceed the worst-case "
                "provider fetch ((OPEN_METEO_MAX_RETRIES + 1) * "
                "OPEN_METEO_TIMEOUT_SECONDS + backoff) by more than 120 seconds; "
                f"worst-case fetch is {worst_case_fetch_seconds:g}s, so the soft "
                f"limit must be above {worst_case_fetch_seconds + 120:g}s"
            )
        if self.analysis_min_resolution_meters > self.analysis_max_resolution_meters:
            raise ValueError("analysis resolution range is inverted")
        if not (
            self.heat_threshold_moderate_c
            < self.heat_threshold_high_c
            < self.heat_threshold_very_high_c
        ):
            raise ValueError("heat thresholds must increase: moderate < high < very high")
        if self.storage_backend is StorageBackend.S3 and not all(
            [self.s3_bucket, self.s3_region, self.s3_access_key_id, self.s3_secret_access_key]
        ):
            raise ValueError(
                "S3_BUCKET, S3_REGION, S3_ACCESS_KEY_ID and S3_SECRET_ACCESS_KEY "
                "are required when STORAGE_BACKEND=s3"
            )
        if self.email_enabled and not (self.email_from_address and self.email_provider_api_key):
            raise ValueError(
                "EMAIL_FROM_ADDRESS and EMAIL_PROVIDER_API_KEY are required when EMAIL_ENABLED=true"
            )
        if self.app_env is AppEnv.TEST:
            self._validate_test_database()
        if self.is_production:
            self._validate_production_rules()
        return self

    def _validate_test_database(self) -> None:
        if not self.test_database_url:
            raise ValueError("TEST_DATABASE_URL is required when APP_ENV=test")
        test_database_name = unquote(urlparse(self.test_database_url).path).lstrip("/")
        # Suffix, not substring: "latest" contains "test" and is not a test
        # database. The integration fixtures apply the same rule before
        # truncating.
        if (
            "/" in test_database_name
            or not test_database_name.endswith("_test")
            or test_database_name == "_test"
        ):
            raise ValueError("TEST_DATABASE_URL must name a database ending in _test")
        if self.test_database_url == self.database_url:
            raise ValueError("TEST_DATABASE_URL must differ from DATABASE_URL")

    def _validate_production_rules(self) -> None:
        if not self.cookie_secure:
            raise ValueError("COOKIE_SECURE=true is required in production")
        if not self.cors_allowed_origins:
            raise ValueError("CORS_ALLOWED_ORIGINS must not be empty in production")
        if self.log_level is LogLevel.DEBUG:
            raise ValueError("LOG_LEVEL=DEBUG is not allowed in production")
        if not self.rate_limit_enabled:
            raise ValueError("RATE_LIMIT_ENABLED=false is not allowed in production")
        if self.database_echo_sql:
            raise ValueError("DATABASE_ECHO_SQL=true is not allowed in production")
        lowered_secret = self.jwt_secret_key.lower()
        if any(marker in lowered_secret for marker in ("replace-with", "placeholder", "changeme")):
            raise ValueError("JWT_SECRET_KEY still holds a placeholder value")


@lru_cache
def get_settings() -> Settings:
    return Settings()
