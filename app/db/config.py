"""Конфигурация подключения к базе данных.

URL выбирается по переменной ``APP_ENV``:

* ``APP_ENV=test`` -> ``TEST_DB_URL``;
* любое другое значение (по умолчанию ``prod``) -> ``PROD_DB_URL``.

Такая же логика используется в ``app/alembic/env.py``, поэтому приложение
и миграции всегда смотрят в одну и ту же БД.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Подхватываем .env, чтобы не зависеть от того, кто и как запускает приложение.
load_dotenv(PROJECT_ROOT / ".env")


def get_database_url() -> str:
    """Возвращает URL БД в зависимости от ``APP_ENV``."""
    app_env = os.getenv("APP_ENV", "prod").strip().lower()
    key = "TEST_DB_URL" if app_env == "test" else "PROD_DB_URL"
    url = os.getenv(key)
    if not url:
        raise RuntimeError(
            f"Не задана переменная окружения {key}. "
            f"Добавьте её в {PROJECT_ROOT / '.env'} (APP_ENV={app_env!r})."
        )
    return url
