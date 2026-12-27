"""Окружение Alembic для асинхронных миграций.

URL подключения берётся из `.env`:

* ``APP_ENV=test`` -> ``TEST_DB_URL`` (unit-тесты);
* ``APP_ENV=func`` -> ``FUNC_TEST_DB_URL`` (живой сервер функциональных тестов);
* любое другое значение (по умолчанию ``prod``) -> ``PROD_DB_URL``.

Так `pytest` (см. ``app/tests/conftest.py``) и команда
``APP_ENV=test uv run alembic ...`` работают с тестовой БД,
а обычный запуск — с продовой.
"""

from __future__ import annotations

import asyncio
import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import engine_from_config, pool
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.ext.asyncio import async_engine_from_config

# Корень проекта и каталог приложения добавляем в sys.path, чтобы `app.*`
# и `db`/`controllers`/`main` импортировались независимо от текущей
# рабочей директории.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
APP_DIR = PROJECT_ROOT / "app"
for _path in (str(APP_DIR), str(PROJECT_ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

# Подхватываем .env, чтобы не зависеть от того, кто и как запускает alembic.
load_dotenv(PROJECT_ROOT / ".env")

# Импортируем пакет db целиком: его __init__ реэкспортирует модели, поэтому
# они регистрируются в Base.metadata (иначе autogenerate предложит удалить
# существующие таблицы вместо создания новых).
#
# ВАЖНО: имя пакета должно совпадать с тем, под которым модели импортирует
# само приложение (``db``), иначе модели загрузятся второй раз под другим
# именем (``app.db``). У advanced_alchemy общий orm_registry/MetaData, поэтому
# повторная регистрация падает с «Table ... is already defined». Это особенно
# важно, когда миграции накатываются in-process из тестов: там ``db`` уже
# импортирован приложением, и повторный импорт под именем ``app.db`` ломает
# metadata.
from db import Base

# Это объект Config из alembic.ini / pyproject.toml.
config = context.config

# Настраиваем логирование, только если реально используется ini-файл.
# При конфигурации через pyproject.toml config_file_name указывает
# на несуществующий alembic.ini, поэтому проверяем наличие файла.
if config.config_file_name is not None and Path(config.config_file_name).is_file():
    fileConfig(config.config_file_name)

# MetaData моделей для autogenerate.
target_metadata = Base.metadata


def get_database_url() -> str:
    """Возвращает URL БД в зависимости от APP_ENV."""
    # Явно переданный URL имеет приоритет. Так тесты (см.
    # ``app/tests/conftest.py``) накатывают миграции на собственную
    # производную БД (например, отдельный SQLite-файл воркера), а не на
    # TEST_DB_URL/FUNC_TEST_DB_URL/PROD_DB_URL из ``APP_ENV``.
    override = config.attributes.get("sqlalchemy_url")
    if override:
        return str(override)

    app_env = os.getenv("APP_ENV", "prod").strip().lower()
    if app_env == "test":
        key = "TEST_DB_URL"
    elif app_env == "func":
        key = "FUNC_TEST_DB_URL"
    else:
        key = "PROD_DB_URL"
    url = os.getenv(key)
    if not url:
        raise RuntimeError(
            f"Не задана переменная окружения {key}. "
            f"Добавьте её в {PROJECT_ROOT / '.env'} (APP_ENV={app_env!r})."
        )
    return url


def run_migrations_offline() -> None:
    """Генерирует SQL-скрипт без подключения к БД."""
    context.configure(
        url=get_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Общая настройка контекста Alembic для sync/async подключения."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        # SQLite не умеет ALTER COLUMN — используем batch-режим.
        render_as_batch=connection.dialect.name == "sqlite",
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Асинхронный режим (например, ``postgresql+asyncpg``)."""
    connectable = async_engine_from_config(
        {"sqlalchemy.url": get_database_url()},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_sync_migrations() -> None:
    """Синхронный fallback (например, ``postgresql+psycopg``)."""
    connectable = engine_from_config(
        {"sqlalchemy.url": get_database_url()},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        do_run_migrations(connection)

    connectable.dispose()


def run_migrations_online() -> None:
    """Запускает online-миграции, выбирая драйвер по URL."""
    if make_url(get_database_url()).get_dialect().is_async:
        asyncio.run(run_async_migrations())
    else:
        run_sync_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
