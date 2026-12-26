import logging
import os
import shutil
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
from config import APP_DIR, BASE_DIR, LOCALES_DIR, TESTS_DIR
from dotenv import load_dotenv

SCREENSHOT_DIR: Path = Path(
    os.getenv("FAILURE_SCREENSHOT_DIR", TESTS_DIR / "failure_screenshots")
)

# Подхватываем .env и помечаем окружение тестовым ДО импорта app.main:
# app/db/config.py выбирает TEST_DB_URL именно по APP_ENV, а SQLAlchemy-плагин
# создаёт engine при импорте приложения.
load_dotenv(BASE_DIR / ".env")
os.environ["APP_ENV"] = "test"

import pytest
from app.main import app, create_app
from babel.support import Translations
from bs4 import BeautifulSoup
from faker import Faker
from litestar import status_codes as sc
from litestar.testing import AsyncTestClient
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from sqlalchemy import event
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (AsyncEngine, AsyncSession,
                                    create_async_engine)
from sqlalchemy.pool import NullPool, StaticPool
from yarl import URL

if TYPE_CHECKING:
    from litestar import Litestar

from contextvars import ContextVar

from db.base import Base
from main import static as sttc

_current_step_data: dict | None = None


@pytest.hookimpl
def pytest_bdd_before_step(request, feature, scenario, step, step_func):
    global _current_step_data
    _current_step_data = {
        "feature": getattr(feature, "filename", None),
        "scenario": scenario.name,
        "step_name": step.name,
        "line_number": getattr(step, "line_number", None),
        "keyword": getattr(step, "keyword", None),
    }


@pytest.hookimpl
def pytest_bdd_after_step(request, feature, scenario, step, step_func, step_func_args):
    global _current_step_data
    _current_step_data = None


def _bdd_step_prefix() -> str:
    """Возвращает префикс с информацией о текущем BDD-шаге.

    Если хук ещё не сработал (или мы вне BDD-шага), возвращает пустую строку.
    """
    global _current_step_data
    step = _current_step_data
    if not step:
        return ""
    line = f":{step['line_number']}" if step.get("line_number") else ""
    feature = step.get("feature") or "feature"
    return (
        f"[{feature}{line}] "
        f"сценарий={step['scenario']!r}, "
        f"шаг={step['keyword'] or ''} {step['step_name']!r}\n"
    )


logger = logging.getLogger(__name__)


def pytest_addoption(parser):
    parser.addoption("--port", action="store", default="8000")
    parser.addoption("--wait-seconds", action="store", default="1")


_translations_cache: dict[str, Translations] = {}


def _get_translation(lang: str) -> Translations:
    """Ленивая загрузка .mo для языка lang (ru/en)."""
    if lang not in _translations_cache:
        _translations_cache[lang] = Translations.load(
            dirname=str(LOCALES_DIR),
            locales=[lang],
            domain="messages",
        )
    return _translations_cache[lang]


def _gettext_for(lang: str) -> Callable[[str], str]:
    """Возвращает функцию gettext для указанного языка."""
    trans = _get_translation(lang)

    def _gt(text: str) -> str:
        return trans.gettext(text)

    return _gt


@pytest.fixture(scope="session", name="gettext_ru")
def gettext_ru() -> Callable[[str], str]:
    trans = _get_translation("ru")

    def _gt(text: str) -> str:
        return trans.gettext(text)

    return _gt


@pytest.fixture(scope="session", name="gettext_en")
def gettext_en() -> Callable[[str], str]:
    trans = _get_translation("en")

    def _gt(text: str) -> str:
        return trans.gettext(text)

    return _gt


@pytest.fixture(scope="session", name="app")
def lsapp() -> Litestar:
    return app


@pytest.fixture(scope="session")
def test_db_url() -> str:
    """URL тестовой БД из переменной окружения TEST_DB_URL (.env)."""
    url = os.getenv("TEST_DB_URL")
    if not url:
        raise RuntimeError(
            "Не задана переменная окружения TEST_DB_URL. "
            f"Добавьте её в {BASE_DIR / '.env'}."
        )
    return url


@pytest.fixture(scope="session")
def func_test_db_url(test_db_url: str) -> str:
    """URL БД живого сервера функциональных тестов (FUNC_TEST_DB_URL из .env).

    Функциональные тесты ходят по HTTP в отдельный процесс (granian),
    запущенный с ``APP_ENV=func``. Этот процесс коммитит напрямую в
    ``FUNC_TEST_DB_URL`` — отдельную базу, чтобы функциональные записи
    не были видны unit-тестам (они работают с ``TEST_DB_URL`` и читают
    закоммиченные данные из неё).

    Для не-SQLite БД (например, PostgreSQL) URL-ы обязаны указывать на разные
    базы: иначе живой сервер коммитит в ту же базу, что читают unit-тесты, и
    получаются плавающие падения вида ``assert 3 == 1`` / ``MultipleResultsFound``.
    Для SQLite это допустимо — unit-тесты всё равно пишут в отдельный файл
    (см. ``db_engine``).
    """
    url = os.getenv("FUNC_TEST_DB_URL")
    if not url:
        raise RuntimeError(
            "Не задана переменная окружения FUNC_TEST_DB_URL. "
            f"Добавьте её в {BASE_DIR / '.env'}."
        )

    test_url = make_url(test_db_url)
    func_url = make_url(url)
    same_target = func_url.get_backend_name() == test_url.get_backend_name() and (
        func_url.host,
        func_url.port,
        func_url.database,
    ) == (test_url.host, test_url.port, test_url.database)
    if test_url.get_backend_name() != "sqlite" and same_target:
        raise RuntimeError(
            "FUNC_TEST_DB_URL совпадает с TEST_DB_URL "
            f"({func_url.host}:{func_url.port}/{func_url.database}). "
            "Живой сервер функциональных тестов коммитит "
            "напрямую в эту базу, поэтому unit-тесты видят его записи и "
            "падают «на пустом месте». Укажите ОТДЕЛЬНУЮ базу, например "
            f"{func_url.set(database=(func_url.database or '') + '_func')}, "
            "и создайте её заранее (для PostgreSQL: "
            f"CREATE DATABASE {func_url.database}_func OWNER "
            f"{func_url.username};)."
        )
    return url


@pytest.fixture(scope="session")
async def home_page_url(url_for) -> str:
    return url_for("index")


@pytest.fixture(scope="session")
async def new_item_page_url(url_for) -> str:
    return url_for("post_new_item")


@pytest.fixture(scope="session")
def static():
    """Возвращает URL статического файла.

    Пример: static('site.css') → '/static/site.css'.
    Второй аргумент t (тип) можно передать явно: static('site.css', 'css')
    или опустить — тип определится по расширению.
    """
    return sttc


@pytest.hookimpl(tryfirst=True)
def pytest_bdd_apply_tag(tag: str, function):
    if tag == "TODO":
        pytest.mark.skip(reason="Не реализовано")(function)
        return True  # говорим pytest-bdd: обработано, дефолт не нужен
    return None  # fallback: тег станет обычным маркером


@pytest.fixture(scope="function")
async def home_page_soup(home_page_html) -> BeautifulSoup:
    return BeautifulSoup(home_page_html, "html.parser")


@pytest.fixture(scope="session")
async def db_engine(test_db_url: str, worker_id: str) -> AsyncIterator[AsyncEngine]:
    """Engine тестовой БД из TEST_DB_URL (один на процесс/worker).

    Для не-SQLite БД (например, PostgreSQL) схему накатывают миграции в
    ``TEST_DB_URL`` — движок подключается к той же базе, поэтому здесь её
    только очищаем. Для SQLite движок работает с ОТДЕЛЬНЫМ производным
    файлом (см. ниже), который миграции не трогают, поэтому схему создаём
    сами (``create_all`` идемпотентен). Дальше каждый тест работает в
    собственной транзакции (см. ``async_session``), поэтому данные между
    тестами не протекают.

    Под xdist (``-n=auto``) каждый worker получает собственный файл SQLite:
    параллельные транзакции в одном файле упираются в ``database is locked``.
    """
    url = make_url(test_db_url)
    is_sqlite: bool = url.get_backend_name() == "sqlite"

    if is_sqlite:
        # Движок тестов ВСЕГДА открывает отдельный файл БД, отличный от
        # TEST_DB_URL. Тот же файл держит открытым живой сервер (granian),
        # запущенный для функциональных тестов: если pytest удалит его в
        # teardown, соединение сервера останется на удалённом inode и
        # следующий запуск упадёт с «attempt to write a readonly database».
        # Под xdist каждый worker получает собственный файл, иначе
        # параллельные транзакции в одном файле упираются в «database is locked».
        root, ext = os.path.splitext(url.database or "")
        suffix = worker_id if worker_id != "master" else "pytest"
        url = url.set(database=f"{root}-{suffix}{ext or '.sqlite'}")

    engine_kwargs: dict = {"echo": False, "poolclass": NullPool}

    if is_sqlite:
        engine_kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        # Для in-memory SQLite нужен StaticPool: иначе каждое соединение
        # получит собственную пустую базу.
        if url.database in (None, "", ":memory:"):
            engine_kwargs["poolclass"] = StaticPool

    engine = create_async_engine(url, **engine_kwargs)

    if is_sqlite:
        # Драйвер pysqlite (и его async-обёртка aiosqlite) в «legacy»-режиме
        # не отправляет BEGIN в SQLite, а откладывает открытие транзакции до
        # первого DML. Из-за этого первый SAVEPOINT, который создаёт сессия
        # (``join_transaction_mode="create_savepoint"``), оказывается самым
        # внешним, и ``RELEASE SAVEPOINT`` из ``auto_commit=True`` реально
        # коммитит данные в файл — они утекают между тестами.
        # Отключаем автотранзакции драйвера и явно шлём BEGIN сами, чтобы
        # внешняя транзакция теста была настоящей, а SAVEPOINT-ы — вложенными.
        @event.listens_for(engine.sync_engine, "connect")
        def _disable_pysqlite_autobegin(dbapi_connection, _record) -> None:
            dbapi_connection.isolation_level = None

        @event.listens_for(engine.sync_engine, "begin")
        def _emit_explicit_begin(conn) -> None:
            conn.exec_driver_sql("BEGIN")

    async with engine.begin() as conn:
        if is_sqlite:
            # SQLite-движок тестов работает с производным файлом
            # (app-test-<worker>.sqlite), а миграции накатываются только в
            # TEST_DB_URL (app-test.sqlite). Без этого схема в производном
            # файле отсутствует и ``table.delete()`` падает с
            # «no such table». create_all идемпотентен (checkfirst=True).
            await conn.run_sync(Base.metadata.create_all)
        for table in reversed(Base.metadata.sorted_tables):
            await conn.execute(table.delete())

    try:
        yield engine
    finally:
        await engine.dispose()
        if is_sqlite and url.database not in (None, "", ":memory:"):
            db_path = Path(url.database)
            db_path.unlink(missing_ok=True)
            # сайд-файлы WAL/SHM, еслиSQLite их успел создать
            for suffix in ("-wal", "-shm"):
                Path(f"{db_path}{suffix}").unlink(missing_ok=True)


@pytest.fixture(scope="function")
async def async_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Сессия теста, изолированная транзакцией.

    Открываем внешнюю транзакцию и биндим к ней сессию в режиме
    ``create_savepoint``. Коммиты внутри теста (в т.ч. ``auto_commit=True``
    в репозиториях) лишь освобождают SAVEPOINT и наружу не уходят, поэтому
    откат внешней транзакции в teardown возвращает БД в исходное состояние.
    """
    async with db_engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(
            bind=conn,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await trans.rollback()


@pytest.fixture(scope="function", autouse=True)
async def clean_live_db(request) -> AsyncIterator[None]:
    """Чистит таблицы в БД живого сервера перед каждым функциональным тестом.

    Функциональные тесты ходят по HTTP в отдельный процесс (granian),
    запущенный с ``APP_ENV=func``: он коммитит напрямую в
    ``FUNC_TEST_DB_URL`` — отдельную от unit-тестов базу.
    Транзакционная изоляция ``async_session`` на этот процесс не
    распространяется, поэтому без явной очистки записи протекают между
    примерами (например, нумерация строк в таблице to-do начинается не с 1).
    Unit-тесты используют собственные сессии и в очистке не нуждаются.

    Подключаемся именно к ``FUNC_TEST_DB_URL`` (а не к ``TEST_DB_URL``
    unit-тестов и не к производному SQLite-файлу из ``db_engine``):
    живой сервер пишет в исходный файл/базу.
    """
    if "func" not in request.keywords:
        yield
        return

    # Запрашиваем фикстуру только для функциональных тестов, чтобы прогон
    # ``just unit`` не требовал наличия FUNC_TEST_DB_URL.
    func_test_db_url = request.getfixturevalue("func_test_db_url")
    url = make_url(func_test_db_url)
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            for table in reversed(Base.metadata.sorted_tables):
                await conn.execute(table.delete())
    finally:
        await engine.dispose()
    yield


@asynccontextmanager
async def _client(
    async_session: AsyncSession,
    *,
    url_to_get_csrf: str | None = None,
) -> AsyncGenerator[httpx.AsyncClient]:
    test_app = create_app(db_session_provider=lambda: async_session)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=test_app, raise_app_exceptions=False),
        base_url="http://testserver",
        follow_redirects=True,
    ) as client:
        if url_to_get_csrf and test_app.csrf_config:
            resp = await client.get(url_to_get_csrf)
            csrf_token = resp.cookies.get(test_app.csrf_config.cookie_name)
            if csrf_token:
                client.headers[test_app.csrf_config.header_name] = csrf_token
                client.cookies[test_app.csrf_config.cookie_name] = csrf_token
        yield client


@pytest.fixture(scope="function")
async def aclient(
    home_page_url: str, async_session: AsyncSession
) -> AsyncIterator[AsyncTestClient[Litestar]]:
    """Асинхронный тестовый клиент (с поддержкой CSRF) для Unit-тестов Litestar."""
    async with _client(
        async_session=async_session, url_to_get_csrf=home_page_url
    ) as client:
        yield client


@pytest.fixture(scope="function")
async def abadclient(
    app: Litestar, async_session: AsyncSession
) -> AsyncIterator[AsyncTestClient[Litestar]]:
    """
    Асинхронный тестовый клиент для Unit-тестов Litestar.
    !!!не использует CSRF!!!
    """
    async with _client(async_session=async_session) as client:
        yield client


@pytest.fixture(scope="function")
async def home_page_html(aclient, home_page_url) -> str:
    response = await aclient.get(home_page_url)
    return response.content.decode("utf8")


@pytest.fixture(scope="function")
def status_code():
    """коды статусов в Litestar"""
    return sc


@pytest.fixture(scope="session")
def url_for(live_server) -> Callable[[str], str]:
    """Возвращает функцию"""

    def _url_for(route_name: str, **path_params) -> str:
        """Строит абсолютный URL по имени маршрута."""
        path = app.route_reverse(route_name, **path_params)
        return f"{live_server.url}{path}"

    return _url_for


@pytest.fixture(scope="function")
def rand_text():
    """Уникальный «случайный» текст для тестовых записей.

    ``fake.unique`` гарантирует, что в пределах теста не будет повторов.
    Прежний mimesis для локали RU брал предложения из фиксированного корпуса
    всего из ~25 строк, поэтому соседние вызовы легко совпадали и, например,
    ``test_displays_only_items_for_that_list`` падал «на пустом месте»
    (obj2.text == obj3.text).
    """
    fake = Faker("ru_RU")

    def _rand_text() -> str:
        return fake.unique.sentence()

    return _rand_text


@pytest.fixture(scope="session")
def base_dir() -> Path:
    """возвращает BASE_DIR для работы с путями"""

    return BASE_DIR


@pytest.fixture(scope="session")
def app_dir() -> Path:
    """возвращает BASE_DIR / 'app' для работы с путями"""

    return APP_DIR


@pytest.fixture(scope="session")
def port(pytestconfig):
    return int(pytestconfig.getoption("port"))


@pytest.fixture(scope="session")
def wait_seconds(pytestconfig):
    return float(pytestconfig.getoption("wait_seconds"))


@pytest.fixture(scope="session")
def live_server(port) -> object:
    class LiveServer:
        url: URL = URL("http://127.0.0.1").with_port(port)

    return LiveServer()


@pytest.fixture(scope="session")
def splinter_webdriver() -> str:
    return "chrome"


@pytest.fixture(scope="session")
def splinter_make_screenshot_on_failure() -> bool:
    return True


def clean_screenshots(screenshot_dir: Path) -> None:
    """Синхронно удаляет всё содержимое директории screenshot_dir (аналог rm -rf dir/*)."""
    if not screenshot_dir.exists():
        return

    for entry in os.scandir(screenshot_dir):
        path = Path(entry.path)
        try:
            if entry.is_dir(follow_symlinks=False):
                # Рекурсивно удаляем поддиректории
                shutil.rmtree(path)
            else:
                # Удаляем файлы
                os.remove(path)
        except OSError:
            # Можно логировать ошибку или просто игнорировать, если нужно «как rm -f»
            logger.exception("Не удалось удалить %s", path)


@pytest.fixture(scope="session")
def splinter_screenshot_dir(request):
    return SCREENSHOT_DIR


@pytest.fixture(scope="session")
def splinter_driver_kwargs():
    """Override Chrome WebDriver options"""
    chrome_options = Options()
    chrome_options.add_argument("--headless=new")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--disable-extensions")
    chrome_options.add_argument("--disable-crash-reporter")
    chrome_options.add_argument("--no-crash-upload")
    chrome_options.add_argument("--log-level=3")
    chrome_options.add_argument("--silent")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-background-timer-throttling")
    chrome_options.add_argument("--disable-backgrounding-occluded-windows")
    chrome_options.add_argument("--disable-renderer-backgrounding")
    chrome_options.add_argument("--disable-client-side-phishing-detection")

    # Устанавливаем Accept-Language по умолчанию в ru
    chrome_options.add_experimental_option("prefs", {"intl.accept_languages": "ru"})

    return {"options": chrome_options}


@pytest.fixture(scope="function")
def waiter(browser, wait_seconds) -> WebDriverWait:
    return WebDriverWait(browser.driver, timeout=wait_seconds)


def pytest_runtest_setup(item):
    """Синхронный хук pytest — запускаем асинхронную очистку."""
    clean_screenshots(SCREENSHOT_DIR)


def pytest_collection_modifyitems(config, items):
    """
    Автоматически добавляет маркер 'func' / 'unit' ко всем тестам,
    находящимся в директории app/tests/{func,unit}.
    """

    for dir in ["func", "unit"]:
        target_dir = TESTS_DIR / dir
        for item in items:
            # item.path — это абсолютный путь к файлу теста
            # Проверяем, находится ли файл внутри целевой директории
            if target_dir in item.path.parents:
                # add_marker безопасен: если маркер уже есть, дубликат не добавится
                item.add_marker(getattr(pytest.mark, dir))
