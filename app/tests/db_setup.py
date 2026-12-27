"""Эталонная тестовая БД и дешёвые копии для воркеров.

Идея оптимизации: миграции накатываются ОДИН раз в «эталонную» БД, а каждый
воркер (и xdist, и одиночный прогон) получает её копию вместо того, чтобы
самостоятельно гонять ``alembic upgrade head``:

* SQLite — копированием файла (``shutil.copyfile``);
* PostgreSQL — серверным копированием ``CREATE DATABASE ... TEMPLATE ...``.

Имя эталонной БД/файла содержит отпечаток миграций (см.
``_migration_fingerprint``), поэтому при добавлении/изменении миграции
автоматически создаётся новая эталонная БД, а не переиспользуется устаревшая.

Модуль намеренно не импортирует ``conftest`` (иначе получился бы цикл
импортов): миграционные помощники и работа с БД живут здесь.
"""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import os
import shutil
import tempfile
from collections.abc import Coroutine
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config as AlembicConfig
from config import APP_DIR
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

# Ключ advisory-lock (произвольное число), которым сериализуем построение
# эталонной БД между xdist-воркерами на PostgreSQL.
_MIGRATION_LOCK_KEY = 0x544444  # "TDD"


def _run_coroutine_blocking[T](coro: Coroutine[Any, Any, T]) -> T:
    """Выполняет корутину синхронно в ОТДЕЛЬНОМ потоке и возвращает результат.

    Нужно для sync-фикстур вроде ``func_worker_db_url``: их может запрашивать
    async-фикстура ``clean_live_db`` через ``request.getfixturevalue``, и тогда
    тело sync-фикстуры исполняется внутри уже работающего цикла событий.
    Прямой ``asyncio.run`` там падает с «asyncio.run() cannot be called from a
    running event loop» (что и валило stress на PostgreSQL-сервере), а в
    отдельном потоке работающего цикла нет.
    """
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()

# --------------------------------------------------------------------------- #
#                        Определение СУБД / миграции                          #
# --------------------------------------------------------------------------- #


def is_sqlite(url: str) -> bool:
    return make_url(url).get_backend_name() == "sqlite"


def is_postgres(url: str) -> bool:
    return make_url(url).get_backend_name() == "postgresql"


def alembic_upgrade(url: str) -> None:
    """Накатывает миграции до ``head`` на указанную БД (синхронный вызов).

    Для async-URL ``app/alembic/env.py`` внутри вызывает ``asyncio.run``,
    поэтому такой вызов нельзя делать прямо из работающего цикла событий —
    его запускают в отдельном потоке через ``asyncio.to_thread``. Для SQLite
    подсовываем синхронный драйвер, и функция вызывается напрямую.

    URL передаём через ``config.attributes``, а не через ``set_main_option``:
    так он не проходит через ``%``-интерполяцию configparser и не ломается на
    паролях/именах с ``%``.
    """
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(APP_DIR / "alembic"))
    cfg.attributes["sqlalchemy_url"] = url
    command.upgrade(cfg, "head")


def migrate_sync(url: str) -> None:
    """Накатывает миграции синхронно (для sync-фикстур, вне цикла событий).

    Для SQLite используем синхронный драйвер напрямую; для остальных —
    ``alembic_upgrade`` (``env.py`` сам сделает ``asyncio.run``).
    """
    if is_sqlite(url):
        alembic_upgrade(str(make_url(url).set(drivername="sqlite")))
    else:
        alembic_upgrade(url)


async def ensure_schema(url: str) -> None:
    """Приводит схему БД к состоянию миграций (``upgrade head``).

    Для SQLite мигрируем синхронным драйвером (pysqlite): это и быстрее, и не
    требует отдельного потока. Для PostgreSQL миграции сериализуем
    advisory-lock-ом, иначе параллельные воркеры гоняют DDL в одну базу
    одновременно.
    """
    if is_sqlite(url):
        alembic_upgrade(str(make_url(url).set(drivername="sqlite")))
        return

    if is_postgres(url):
        lock_engine = create_async_engine(url, poolclass=NullPool)
        async with lock_engine.connect() as conn:
            await conn.execute(
                text("SELECT pg_advisory_lock(:key)"), {"key": _MIGRATION_LOCK_KEY}
            )
            try:
                await asyncio.to_thread(alembic_upgrade, url)
            finally:
                await conn.execute(
                    text("SELECT pg_advisory_unlock(:key)"),
                    {"key": _MIGRATION_LOCK_KEY},
                )
        await lock_engine.dispose()
        return

    await asyncio.to_thread(alembic_upgrade, url)


# --------------------------------------------------------------------------- #
#                      Имена эталонной БД и копии воркера                     #
# --------------------------------------------------------------------------- #


def _migration_fingerprint() -> str:
    """Короткий отпечаток набора миграций (имена + содержимое файлов).

    Меняется при добавлении/изменении/удалении миграции — тогда строится
    новая эталонная БД, а старая не переиспользуется с устаревшей схемой.
    """
    versions_dir = APP_DIR / "alembic" / "versions"
    digest = hashlib.sha1()
    for path in sorted(versions_dir.glob("*.py")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:8]


def _split_sqlite_name(database: str | None) -> tuple[str, str]:
    """Разбивает имя sqlite-файла на (база, расширение)."""
    root, ext = os.path.splitext(database or "")
    return root, ext or ".sqlite"


def _is_memory_sqlite(database: str | None) -> bool:
    return database in (None, "", ":memory:")


def reference_url(base_url: str) -> str:
    """URL эталонной БД (мигрируется один раз, служит источником копий)."""
    parsed = make_url(base_url)
    fingerprint = _migration_fingerprint()
    if parsed.get_backend_name() == "sqlite":
        root, ext = _split_sqlite_name(parsed.database)
        return str(parsed.set(database=f"{root}-ref-{fingerprint}{ext}"))
    return str(parsed.set(database=f"{parsed.database}_ref_{fingerprint}"))


def worker_db_url(base_url: str, worker_id: str) -> str:
    """URL копии БД для конкретного воркера (xdist или ``master``)."""
    parsed = make_url(base_url)
    fingerprint = _migration_fingerprint()
    if parsed.get_backend_name() == "sqlite":
        root, ext = _split_sqlite_name(parsed.database)
        return str(parsed.set(database=f"{root}-{worker_id}-{fingerprint}{ext}"))
    return str(parsed.set(database=f"{parsed.database}_{worker_id}_{fingerprint}"))


# --------------------------------------------------------------------------- #
#                                 SQLite                                      #
# --------------------------------------------------------------------------- #


def _remove_sqlite_files(url: str) -> None:
    """Удаляет sqlite-файл и его сайд-файлы (WAL/SHM)."""
    database = make_url(url).database
    if _is_memory_sqlite(database):
        return
    path = Path(database)
    path.unlink(missing_ok=True)
    for suffix in ("-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)


def _copy_sqlite_files(src_url: str, dst_url: str) -> None:
    """Копирует sqlite-файл вместе с сайд-файлами (WAL/SHM), если они есть."""
    src = Path(make_url(src_url).database)
    dst = Path(make_url(dst_url).database)
    shutil.copyfile(src, dst)
    for suffix in ("-wal", "-shm"):
        side_src = Path(f"{src}{suffix}")
        if side_src.exists():
            shutil.copyfile(side_src, Path(f"{dst}{suffix}"))


def _ensure_sqlite_reference(base_url: str) -> str:
    """Строит эталонный sqlite-файл один раз (под файловой блокировкой)."""
    ref = reference_url(base_url)
    ref_path = Path(make_url(ref).database)

    ref_path.parent.mkdir(parents=True, exist_ok=True)
    # Блокировку держим во временном каталоге, чтобы не сорить в репозитории
    # (рядом с БД остался бы невидимый для ``*.sqlite`` файл ``*.lock``).
    lock_name = hashlib.sha1(str(ref_path).encode()).hexdigest()
    lock_path = Path(tempfile.gettempdir()) / f"tdd-ref-{lock_name}.lock"
    with open(lock_path, "w") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            if not ref_path.exists():
                _remove_sqlite_files(ref)
                migrate_sync(ref)
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)
    return ref


def _copy_sqlite_worker(base_url: str, worker_id: str) -> str:
    """Копирует эталонный sqlite-файл в файл воркера."""
    ref = _ensure_sqlite_reference(base_url)
    target = worker_db_url(base_url, worker_id)
    _remove_sqlite_files(target)
    _copy_sqlite_files(ref, target)
    return target


async def _prepare_sqlite_worker(base_url: str, worker_id: str) -> str:
    """Возвращает URL копии эталонной БД для воркера."""
    if _is_memory_sqlite(make_url(base_url).database):
        # Для in-memory копия невозможна — просто мигрируем «на месте».
        await ensure_schema(base_url)
        return base_url
    return _copy_sqlite_worker(base_url, worker_id)


# --------------------------------------------------------------------------- #
#                               PostgreSQL                                    #
# --------------------------------------------------------------------------- #


def _admin_url(base_url: str) -> str:
    """URL для админ-подключения (CREATE/DROP DATABASE).

    Подключаемся к самой ``base_url``-базе: ``CREATE DATABASE`` — операция
    уровня кластера, её можно выполнять из любой БД (главное — не в
    транзакции, см. ``_admin_engine``). Так не требуем доступа к служебной
    ``postgres``.
    """
    return base_url


def _admin_engine(base_url: str) -> AsyncEngine:
    """Engine с AUTOCOMMIT: CREATE/DROP DATABASE нельзя выполнять в транзакции."""
    return create_async_engine(
        _admin_url(base_url),
        isolation_level="AUTOCOMMIT",
        poolclass=NullPool,
    )


async def _ensure_pg_reference(base_url: str) -> str:
    """Строит эталонную БД PostgreSQL один раз (под advisory-lock-ом)."""
    ref = reference_url(base_url)
    ref_name = make_url(ref).database
    engine = _admin_engine(base_url)
    try:
        async with engine.connect() as conn:
            await conn.execute(
                text("SELECT pg_advisory_lock(:key)"), {"key": _MIGRATION_LOCK_KEY}
            )
            try:
                exists = await conn.scalar(
                    text("SELECT 1 FROM pg_database WHERE datname = :name"),
                    {"name": ref_name},
                )
                if exists is None:
                    # TEMPLATE template0 (а не template1 по умолчанию): у
                    # template0 datcollversion = NULL, поэтому он не попадает
                    # под проверку версии коллации. Иначе на серверах, где
                    # обновили glibc, ловим:
                    #   template database "template1" has a collation version mismatch
                    await conn.execute(
                        text(f'CREATE DATABASE "{ref_name}" TEMPLATE template0')
                    )
                    # Мигрируем эталон сразу, пока держим блокировку: остальные
                    # воркеры увидят готовую БД и не станут мигрировать повторно.
                    await asyncio.to_thread(alembic_upgrade, ref)
            finally:
                await conn.execute(
                    text("SELECT pg_advisory_unlock(:key)"),
                    {"key": _MIGRATION_LOCK_KEY},
                )
    finally:
        await engine.dispose()
    return ref


async def _prepare_pg_worker(base_url: str, worker_id: str) -> str:
    """Создаёт копию эталонной БД для воркера через ``TEMPLATE``."""
    ref = await _ensure_pg_reference(base_url)
    ref_name = make_url(ref).database
    target = worker_db_url(base_url, worker_id)
    target_name = make_url(target).database

    engine = _admin_engine(base_url)
    try:
        async with engine.connect() as conn:
            # На случай оставшейся с прошлого прогона БД; FORCE рвёт соединения.
            await conn.execute(
                text(f'DROP DATABASE IF EXISTS "{target_name}" WITH (FORCE)')
            )
            await conn.execute(
                text(f'CREATE DATABASE "{target_name}" TEMPLATE "{ref_name}"')
            )
    finally:
        await engine.dispose()
    return target


async def _cleanup_pg_worker(base_url: str, worker_id: str) -> None:
    """Удаляет копию БД воркера (рвя возможные соединения через FORCE)."""
    await _drop_pg_database(base_url, worker_db_url(base_url, worker_id))


async def _drop_pg_database(base_url: str, target_url: str) -> None:
    """Удаляет PostgreSQL-базу ``target_url`` (рвя соединения через FORCE)."""
    target_name = make_url(target_url).database
    engine = _admin_engine(base_url)
    try:
        async with engine.connect() as conn:
            await conn.execute(
                text(f'DROP DATABASE IF EXISTS "{target_name}" WITH (FORCE)')
            )
    finally:
        await engine.dispose()


# --------------------------------------------------------------------------- #
#                          Публичный API (async/sync)                         #
# --------------------------------------------------------------------------- #


async def prepare_worker_db(base_url: str, worker_id: str) -> str:
    """Готовит отдельную БД воркера и возвращает её URL.

    SQLite — копия файла эталонной БД; PostgreSQL — копия через ``TEMPLATE``.
    """
    if is_sqlite(base_url):
        return await _prepare_sqlite_worker(base_url, worker_id)
    if is_postgres(base_url):
        return await _prepare_pg_worker(base_url, worker_id)
    await ensure_schema(base_url)
    return base_url


async def cleanup_worker_db(base_url: str, worker_id: str) -> None:
    """Удаляет БД/файл воркера после прогона."""
    if is_sqlite(base_url):
        _remove_sqlite_files(worker_db_url(base_url, worker_id))
        return
    if is_postgres(base_url):
        await _cleanup_pg_worker(base_url, worker_id)


def prepare_worker_db_sync(base_url: str, worker_id: str) -> str:
    """Синхронная обёртка ``prepare_worker_db`` (для sync-фикстур)."""
    if is_sqlite(base_url) and not _is_memory_sqlite(make_url(base_url).database):
        # Файловый SQLite не требует цикла событий — не создаём лишний.
        return _copy_sqlite_worker(base_url, worker_id)
    return _run_coroutine_blocking(prepare_worker_db(base_url, worker_id))


def cleanup_worker_db_sync(base_url: str, worker_id: str) -> None:
    """Синхронная обёртка ``cleanup_worker_db`` (для sync-фикстур)."""
    if is_sqlite(base_url):
        _remove_sqlite_files(worker_db_url(base_url, worker_id))
        return
    _run_coroutine_blocking(cleanup_worker_db(base_url, worker_id))


def drop_reference_db(base_url: str) -> None:
    """Удаляет закэшированную эталонную БД (для ручного сброса).

    Нужна команде ``just reset-func-test``: эталон — это кэш со схемой,
    полученной миграциями. Обычно его пересборка не требуется (имя содержит
    отпечаток миграций, поэтому при их изменении создаётся новый эталон), но
    при явном «полном сбросе» логично убрать и его.
    """
    ref = reference_url(base_url)
    if is_sqlite(base_url):
        _remove_sqlite_files(ref)
        return
    if is_postgres(base_url):
        _run_coroutine_blocking(_drop_pg_database(base_url, ref))
