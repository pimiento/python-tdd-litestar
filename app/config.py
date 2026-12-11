from pydantic_settings import BaseSettings

from main import BASE_DIR


class Settings(BaseSettings):
    # Значение по умолчанию соответствует формату асинхронного подключения к PostgreSQL
    DATABASE_URL: str = "sqlite+aiosqlite:///:memory:"

    class Config:
        env_file = BASE_DIR / ".env"


settings = Settings()
