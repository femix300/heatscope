import os

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope"
)
os.environ.setdefault(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope_test",
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET_KEY", "test-only-secret-key-with-enough-length-0123456789")

import pytest

from app.core.config import AppEnv, Settings


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env=AppEnv.TEST,
        database_url="postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope",
        test_database_url=(
            "postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope_test"
        ),
        redis_url="redis://localhost:6379/0",
        jwt_secret_key="test-only-secret-key-with-enough-length-0123456789",
    )
