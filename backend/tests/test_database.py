import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import text


async def test_sqlite_pragmas_foreign_keys_and_utc(app_factory):
    from sqlalchemy.exc import IntegrityError
    import pytest
    from app.models import APIKey, utcnow

    async with app_factory() as (app, _, _):
        async with app.state.sessions() as session:
            assert (await session.execute(text("PRAGMA foreign_keys"))).scalar() == 1
            assert (
                await session.execute(text("PRAGMA journal_mode"))
            ).scalar() == "wal"
            assert (
                await session.execute(text("PRAGMA busy_timeout"))
            ).scalar() == 10000
            session.add(
                APIKey(
                    user_id=999,
                    key_hash="x" * 64,
                    key_prefix="test",
                    active_slot=1,
                    expires_at=utcnow(),
                )
            )
            with pytest.raises(IntegrityError):
                await session.commit()


def test_alembic_roundtrip_and_model_parity(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite+aiosqlite:///{tmp_path / 'migrations.db'}",
    }
    for args in (
        ("upgrade", "head"),
        ("check",),
        ("downgrade", "base"),
        ("upgrade", "head"),
    ):
        result = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=backend,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr
