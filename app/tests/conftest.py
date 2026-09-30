from collections.abc import Callable
from pathlib import Path

import pytest
from main import app
from mimesis import Generic
from mimesis.locales import Locale
from selenium import webdriver
from selenium.webdriver import FirefoxOptions
from yarl import URL

# .../app
BASE_DIR = Path(__file__).resolve().parents[2]


def pytest_addoption(parser):
    parser.addoption("--port", action="store", default="8000")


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

    return BASE_DIR / "app"


@pytest.fixture(scope="session")
def port(pytestconfig):
    return int(pytestconfig.getoption("port"))


@pytest.fixture(scope="session")
def live_server(port) -> object:
    class LiveServer:
        url: URL = URL("http://127.0.0.1").with_port(port)

    return LiveServer()


@pytest.fixture(scope="session")
def splinter_webdriver() -> str:
    return "firefox"


@pytest.fixture(scope="session")
def splinter_make_screenshot_on_failure() -> bool:
    return True


@pytest.fixture(scope="session")
def splinter_driver_kwargs():
    """Override Firefox WebDriver options"""
    opts = FirefoxOptions()
    opts.add_argument("--headless")
    return {"options": opts}


@pytest.fixture
def url_for(live_server) -> Callable[[str], str]:
    """Возвращает функцию"""

    def _url_for(route_name: str, **path_params) -> str:
        """"""
        path = app.route_reverse(route_name, **path_params)
        return f"{live_server.url}{path}"

    return _url_for
