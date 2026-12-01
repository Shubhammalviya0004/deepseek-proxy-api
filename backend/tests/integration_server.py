"""Isolated, credential-free backend for the real HTTP frontend integration check.

No fake upstream responses are served: chat returns the genuine configuration error.
"""

import tempfile
from pathlib import Path

import uvicorn
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app
from app.models import Base


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="deepseek-integration-") as folder:
        settings = Settings(
            _env_file=None,
            app_env="test",
            api_key_encryption_key_file=Path(folder) / "proxy-key-encryption.key",
            deepseek_api_key=SecretStr(""),
            database_url=SecretStr(
                f"sqlite+aiosqlite:///{Path(folder) / 'integration.db'}"
            ),
            auth_rate_limit_per_minute=1000,
        )
        app = create_app(settings)
        original_lifespan = app.router.lifespan_context

        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def lifespan(application):
            async with original_lifespan(application):
                async with application.state.engine.begin() as connection:
                    await connection.run_sync(Base.metadata.create_all)
                    from sqlalchemy import text
                    await connection.execute(text("INSERT INTO quota_lock (id, revision) SELECT 1, 0 WHERE NOT EXISTS (SELECT 1 FROM quota_lock WHERE id = 1)"))
                yield

        app.router.lifespan_context = lifespan
        uvicorn.run(app, host="127.0.0.1", port=8001, access_log=False)
