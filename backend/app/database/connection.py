from pathlib import Path

from sqlalchemy import event
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import BACKEND_DIR, Settings


def database_url(settings: Settings) -> str:
    url = make_url(settings.database_url.get_secret_value())
    if (
        url.drivername.startswith("sqlite")
        and url.database
        and url.database != ":memory:"
    ):
        path = Path(url.database)
        if not path.is_absolute():
            path = BACKEND_DIR / path
        path.parent.mkdir(parents=True, exist_ok=True)
        url = url.set(database=str(path))
    return url.render_as_string(hide_password=False)


def create_database(settings: Settings):
    engine = create_async_engine(database_url(settings), echo=False, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine.sync_engine, "connect")
        def sqlite_pragmas(connection, _):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=10000")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine, async_sessionmaker(engine, expire_on_commit=False)
