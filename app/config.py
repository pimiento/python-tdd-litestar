import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR: Path = Path(__file__).resolve().parents[1]
APP_DIR: Path = BASE_DIR / "app"
LOCALES_DIR: Path = APP_DIR / "locales"
TEMPLATES_DIR: Path = APP_DIR / "templates"
STATIC_DIR: Path = APP_DIR / "static"
TESTS_DIR: Path = APP_DIR / "tests"


class Settings(BaseSettings):
    # Значение по умолчанию соответствует формату асинхронного подключения к PostgreSQL
    DATABASE_URL: str = "sqlite+aiosqlite:///:memory:"

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        extra="forbid",
    )

    prod_base_url: str
    prod_db_url: str
    test_db_url: str
    func_test_db_url: str
    session_secret: str
    csrf_secret: str


settings = Settings()


SQLALCHEMY_LOG_LEVEL = os.getenv("SQLALCHEMY_LOG_LEVEL", "WARNING").upper()
DEBUG_FLAG = os.getenv("DEBUG_FLAG", "False").lower() in ("true", "1", "yes")
CSRF_SECRET = os.getenv("CSRF_SECRET", "SUPERSECRET_CSRF_KEY")


__ALL__ = [
    BASE_DIR,
    APP_DIR,
    TEMPLATES_DIR,
    STATIC_DIR,
    TESTS_DIR,
    SQLALCHEMY_LOG_LEVEL,
    DEBUG_FLAG,
    CSRF_SECRET,
]
