from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment and .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "HamtaChat"
    APP_VERSION: str = "1.0.0"
    HOST: str = "0.0.0.0"
    PORT: int = 8080
    DEBUG: bool = False

    DATA_DIR: str = "./data"
    DATABASE_URL: str = ""

    SECRET_KEY: str = ""
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 14
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: str = "lax"

    INITIAL_ADMIN_USERNAME: str = "admin"
    INITIAL_ADMIN_PASSWORD: str = "Admin@123456"

    MAX_UPLOAD_SIZE_MB: int = 25
    DEFAULT_MAX_CONCURRENCY: int = 8
    DEFAULT_REQUEST_TIMEOUT_SEC: int = 120

    WHISPER_MODEL_PATH: str = ""
    PIPER_MODEL_PATH: str = ""
    PIPER_BINARY_PATH: str = "piper"

    @property
    def data_path(self) -> Path:
        p = Path(self.DATA_DIR).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def db_dir(self) -> Path:
        p = self.data_path / "db"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def uploads_dir(self) -> Path:
        p = self.data_path / "uploads"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def vectors_dir(self) -> Path:
        p = self.data_path / "vectors"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def models_config_dir(self) -> Path:
        p = self.data_path / "models-config"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def logs_dir(self) -> Path:
        p = self.data_path / "logs"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def knowledge_packs_dir(self) -> Path:
        p = self.data_path / "knowledge-packs"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def backups_dir(self) -> Path:
        p = self.data_path / "backups"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def resolved_database_url(self) -> str:
        if self.DATABASE_URL.strip():
            return self.DATABASE_URL.strip()
        db_file = (self.db_dir / "hamtachat.db").as_posix()
        return f"sqlite+aiosqlite:///{db_file}"

    @property
    def sync_database_url(self) -> str:
        url = self.resolved_database_url
        return url.replace("+aiosqlite", "").replace("+asyncpg", "")

    @property
    def resolved_secret_key(self) -> str:
        if self.SECRET_KEY.strip():
            return self.SECRET_KEY.strip()
        key_file = self.models_config_dir / ".secret_key"
        if key_file.exists():
            content = key_file.read_text(encoding="utf-8").strip()
            if content:
                return content
        generated = secrets.token_urlsafe(48)
        key_file.write_text(generated, encoding="utf-8")
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
        return generated

    @property
    def static_dir(self) -> Path:
        return Path(__file__).resolve().parent.parent / "static"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
