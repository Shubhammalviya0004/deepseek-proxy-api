from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
VERIFIED_MODELS = ("deepseek-flash", "deepseek-v4-pro")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", extra="ignore", case_sensitive=False
    )

    app_name: str = "DeepSeek Proxy API"
    app_env: Literal["development", "test", "production"] = "development"
    app_host: str = "127.0.0.1"
    app_port: int = Field(8000, ge=1, le=65535)
    debug: bool = False
    database_url: SecretStr = SecretStr("sqlite+aiosqlite:///./data/proxy.db")
    deepseek_api_key: SecretStr = SecretStr("")
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: Literal["deepseek-flash", "deepseek-v4-pro"] = "deepseek-flash"
    api_key_prefix: str = Field("proxy_", pattern=r"^[a-zA-Z_]{3,20}$")
    api_key_expiry_days: int = Field(30, ge=1, le=365)
    api_key_encryption_key: SecretStr = SecretStr("")
    api_key_encryption_key_file: Path = BACKEND_DIR / "data" / "proxy-key-encryption.key"
    rate_limit_per_minute: int = Field(30, ge=1)
    auth_rate_limit_per_minute: int = Field(10, ge=1)
    admin_login_failure_alert_threshold: int = Field(5, ge=1, le=10000)
    operational_alert_threshold: int = Field(5, ge=1, le=10000)
    request_spike_alert_threshold: int = Field(100, ge=1, le=1000000)
    quota_alert_percent: int = Field(80, ge=1, le=100)
    deepseek_connect_timeout: float = Field(10, gt=0)
    deepseek_read_timeout: float = Field(120, gt=0)
    deepseek_write_timeout: float = Field(30, gt=0)
    deepseek_pool_timeout: float = Field(10, gt=0)
    frontend_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    max_request_body_bytes: int = Field(1048576, ge=256)
    max_messages_per_request: int = Field(100, ge=1)
    max_concurrent_requests_per_user: int = Field(3, ge=1)
    reservation_lease_seconds: int = Field(60, ge=15, le=3600)
    reservation_heartbeat_seconds: int = Field(10, ge=1, le=1200)
    reservation_recovery_interval_seconds: int = Field(15, ge=1, le=3600)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @model_validator(mode="after")
    def reservation_intervals(self):
        if self.reservation_heartbeat_seconds * 2 >= self.reservation_lease_seconds:
            raise ValueError("Reservation heartbeat must be less than half the lease duration")
        return self

    @field_validator("debug", mode="before")
    @classmethod
    def debug_mode(cls, value):
        # Some Windows developer environments define DEBUG=release globally.
        return False if value == "release" else value

    @field_validator("deepseek_base_url")
    @classmethod
    def official_url(cls, value: str) -> str:
        # An operator cannot accidentally turn this service into an SSRF proxy.
        if value.rstrip("/") not in (
            "https://api.deepseek.com",
            "https://api.deepseek.com/v1",
        ):
            raise ValueError("Use the official HTTPS DeepSeek endpoint")
        return value.rstrip("/")

    @field_validator("frontend_origins")
    @classmethod
    def explicit_origins(cls, values: list[str]) -> list[str]:
        for value in values:
            parts = urlsplit(value)
            if (
                parts.scheme not in ("http", "https")
                or not parts.netloc
                or parts.path
                or "*" in value
            ):
                raise ValueError("Use explicit HTTP origins without paths or wildcards")
        return values
