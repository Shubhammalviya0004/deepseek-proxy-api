import uvicorn

from app.core.config import Settings

settings = Settings()
uvicorn.run(
    "app.main:app",
    host=settings.app_host,
    port=settings.app_port,
    reload=settings.app_env == "development",
    access_log=False,
)
