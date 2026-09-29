import pytest
from mimesis import Generic
from mimesis.locales import Locale
from selenium import webdriver
from selenium.webdriver import FirefoxOptions


def pytest_addoption(parser):
    parser.addoption("--port", action="store", default="8000")


@pytest.fixture(scope="function")
def rand_text():
    generic = Generic(locale=Locale.RU)
    return generic.text.sentence


@pytest.fixture(scope="session")
def port(pytestconfig):
    return pytestconfig.getoption("port")


@pytest.fixture(scope="session")
def live_server(pytestconfig):
    class LiveServer:
        url = f"http://127.0.0.1:{pytestconfig.getoption('port')}"
    return LiveServer()


@pytest.fixture(scope="session")
def browser():
    opts = FirefoxOptions()
    opts.add_argument("--headless")
    browser = webdriver.Firefox(options=opts)
    yield browser
    browser.quit()
