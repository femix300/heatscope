"""Export the backend OpenAPI document for the frontend type generator.

Run from backend/ so the app package is importable, for example:
    uv run python ../tools/export_openapi.py ../frontend/src/app/api/openapi.json
    uv run python ../tools/export_openapi.py --check ../frontend/src/app/api/openapi.json
"""

import argparse
import json
import sys
from pathlib import Path

from app.core.config import AppEnv, Settings
from app.main import create_app


def openapi_document() -> str:
    # Pinned throwaway values keep the snapshot independent of a developer
    # .env; nothing here connects to a database or Redis.
    settings = Settings(
        _env_file=None,
        app_env=AppEnv.TEST,
        database_url="postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope",
        test_database_url="postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope_test",
        redis_url="redis://localhost:6379/0",
        jwt_secret_key="openapi-export-only-secret-key-0123456789",
        cors_allowed_origins=["http://localhost:4200"],
    )
    app = create_app(settings=settings, readiness_checks={})
    return json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="Snapshot path to write or check.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail instead of writing when the snapshot differs from the backend.",
    )
    args = parser.parse_args()
    document = openapi_document()
    if args.check:
        current = args.path.read_text(encoding="utf-8") if args.path.exists() else ""
        if current != document:
            print(
                f"{args.path} is stale; run npm run generate:api in frontend/.",
                file=sys.stderr,
            )
            return 1
        return 0
    args.path.parent.mkdir(parents=True, exist_ok=True)
    args.path.write_text(document, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
