import pytest
from mimesis import Generic
from mimesis.locales import Locale
from selenium import webdriver
from selenium.webdriver import FirefoxOptions
from yarl import URL


def pytest_addoption(parser):
    parser.addoption("--port", action="store", default="8000")


@pytest.fixture(scope="function")
def rand_text():
    generic = Generic(locale=Locale.RU)
    return generic.text.sentence


@pytest.fixture(scope="session")
def port(pytestconfig):
    return int(pytestconfig.getoption("port"))


@pytest.fixture(scope="session")
def live_server(port):
    class LiveServer:
        url: URL = URL("http://127.0.0.1").with_port(port)

    return LiveServer()


@pytest.fixture(scope="session")
def browser():
    opts = FirefoxOptions()
    opts.add_argument("--headless")
    browser = webdriver.Firefox(options=opts)
    yield browser
    browser.quit()
