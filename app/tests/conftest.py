import logging
import os
import shutil
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from dotenv import load_dotenv
from httpx import Cookies

BASE_DIR: Path = Path(__file__).resolve().parents[2]
APP_DIR: Path = BASE_DIR / "app"
TESTS_DIR: Path = APP_DIR / "tests"
SCREENSHOT_DIR: Path = TESTS_DIR / "failure_screenshots"

# Подхватываем .env и помечаем окружение тестовым ДО импорта app.main:
# app/db/config.py выбирает TEST_DB_URL именно по APP_ENV, а SQLAlchemy-плагин
# создаёт engine при импорте приложения.
load_dotenv(BASE_DIR / ".env")
os.environ["APP_ENV"] = "test"

import pytest
from app.main import app
from bs4 import BeautifulSoup
from litestar import status_codes as sc
from litestar.testing import AsyncTestClient
from mimesis import Generic
from mimesis.locales import Locale
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (AsyncSession, async_sessionmaker,
                                    create_async_engine)
from sqlalchemy.pool import NullPool, StaticPool
from yarl import URL

if TYPE_CHECKING:
    from litestar import Litestar

from db.todo import Base

logger = logging.getLogger(__name__)

app.debug = True


def pytest_addoption(parser):
    parser.addoption("--port", action="store", default="8000")
    parser.addoption("--wait-seconds", action="store", default="1")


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
async def home_page_url(url_for) -> str:
    return url_for("index")


@pytest.fixture(scope="module")
async def home_page_soup(home_page_html) -> BeautifulSoup:
    return BeautifulSoup(home_page_html, "html.parser")


@pytest.fixture(scope="function")
async def async_session(test_db_url: str) -> AsyncIterator[AsyncSession]:
    """Сессия, подключённая к тестовой БД из TEST_DB_URL.

    Схема создаётся при необходимости (``create_all`` идемпотентен),
    а данные очищаются перед каждым тестом, чтобы результат не зависел
    от предыдущих прогонов.
    """
    url = make_url(test_db_url)
    engine_kwargs: dict = {"echo": False, "poolclass": NullPool}

    if url.get_backend_name() == "sqlite":
        engine_kwargs["connect_args"] = {"check_same_thread": False}
        # Для in-memory SQLite нужен StaticPool: иначе каждое соединение
        # получит собственную пустую базу.
        if url.database in (None, "", ":memory:"):
            engine_kwargs["poolclass"] = StaticPool

    engine = create_async_engine(url, **engine_kwargs)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        for table in reversed(Base.metadata.sorted_tables):
            await conn.execute(table.delete())

    async_session_maker = async_sessionmaker(
        engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )

    try:
        async with async_session_maker() as session:
            yield session
            await session.rollback()
    finally:
        await engine.dispose()


@asynccontextmanager
async def _client(
    app: Litestar,
    *,
    use_csrf: bool = False,
    csrf_url: str | None = None,
) -> AsyncIterator[AsyncTestClient[Litestar]]:
    """Общая логика создания тестового клиента (с CSRF или без)."""
    async with AsyncTestClient(app=app) as client:
        if use_csrf and app.csrf_config and csrf_url:
            resp = await client.get(csrf_url)
            csrf_token = resp.cookies.get(app.csrf_config.cookie_name)
            if csrf_token:
                client.headers[app.csrf_config.header_name] = csrf_token
                client.cookies[app.csrf_config.cookie_name] = csrf_token
        yield client


@pytest.fixture(scope="session")
async def aclient(
    app: Litestar, home_page_url: str
) -> AsyncIterator[AsyncTestClient[Litestar]]:
    """Асинхронный тестовый клиент (с поддержкой CSRF) для Unit-тестов Litestar."""
    async with _client(app, use_csrf=True, csrf_url=home_page_url) as client:
        yield client


@pytest.fixture(scope="function")
async def _aclient(
    app: Litestar, home_page_url: str
) -> AsyncIterator[AsyncTestClient[Litestar]]:
    """
    Асинхронный тестовый клиент для Unit-тестов Litestar
    на уровне функции, а не сессии.
    !!!не использует CSRF!!!
    """
    async with _client(app, use_csrf=True, csrf_url=home_page_url) as client:
        yield client


@pytest.fixture(scope="session")
async def abadclient(app: Litestar) -> AsyncIterator[AsyncTestClient[Litestar]]:
    """
    Асинхронный тестовый клиент для Unit-тестов Litestar.
    !!!не использует CSRF!!!
    """
    async with _client(app, use_csrf=False) as client:
        yield client


@pytest.fixture(scope="function")
async def _abadclient(app: Litestar) -> AsyncIterator[AsyncTestClient[Litestar]]:
    """
    Асинхронный тестовый клиент для Unit-тестов Litestar
    на уровне функции, а не сессии.
    """
    async with _client(app, use_csrf=False) as client:
        yield client


@pytest.fixture(scope="module")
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
    generic = Generic(locale=Locale.RU)
    return generic.text.sentence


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
    """Override Firefox WebDriver options"""
    chrome_options = Options()
    chrome_options.add_argument("--headless=new")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--disable-extensions")
    chrome_options.add_argument(
        "--disable-crash-reporter"
    )  # Отключает репортер падений
    chrome_options.add_argument("--no-crash-upload")
    chrome_options.add_argument("--log-level=3")  # Отключает лишние логи
    chrome_options.add_argument("--silent")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-background-timer-throttling")
    chrome_options.add_argument("--disable-backgrounding-occluded-windows")
    chrome_options.add_argument("--disable-renderer-backgrounding")
    chrome_options.add_argument("--disable-client-side-phishing-detection")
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
