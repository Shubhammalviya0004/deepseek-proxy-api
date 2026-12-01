"""Isolated local browser-test server; upstream is always mocked, never billable."""
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import uvicorn
from pydantic import SecretStr
from sqlalchemy import text

from app.core.config import Settings
from app.core.security import hash_password
from app.main import create_app
from app.models import Base, User


async def mock_provider(request):
    payload = __import__("json").loads(request.content)
    if payload.get("stream"):
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=(
            b'data: {"model":"deepseek-flash","choices":[{"delta":{"content":"Mock answer"}}]}\n\n'
            b'data: {"usage":{"prompt_tokens":4,"completion_tokens":2,"total_tokens":6},"choices":[]}\n\n'
            b'data: [DONE]\n\n'))
    return httpx.Response(200, json={"model": "deepseek-flash", "choices": [{"message": {"role": "assistant", "content": "Mock answer"}}],
                                      "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6}})


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="proxy-browser-test-") as folder:
        settings = Settings(_env_file=None, app_env="test", database_url=SecretStr(f"sqlite+aiosqlite:///{Path(folder) / 'browser.db'}"),
                            api_key_encryption_key_file=Path(folder) / "key", deepseek_api_key=SecretStr("browser-test-only"),
                            frontend_origins=["http://127.0.0.1:5174"], auth_rate_limit_per_minute=1000)
        app = create_app(settings, httpx.MockTransport(mock_provider))
        original = app.router.lifespan_context

        @asynccontextmanager
        async def lifespan(application):
            async with original(application):
                async with application.state.engine.begin() as conn:
                    await conn.run_sync(Base.metadata.create_all)
                    await conn.execute(text("INSERT INTO quota_lock (id, revision) VALUES (1, 0)"))
                async with application.state.sessions.begin() as session:
                    session.add(User(username="test_admin", email="browser-admin@example.com", password_hash=await hash_password("BrowserTestOnly42!"), role="admin", approval_status="approved", is_active=True))
                yield

        app.router.lifespan_context = lifespan
        uvicorn.run(app, host="127.0.0.1", port=8002, log_level="warning", access_log=False)
