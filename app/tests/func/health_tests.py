import pytest
from selenium.webdriver.common.by import By


@pytest.mark.parametrize(
    "uri", ["статус-сервера", "статус-сервера/", "health", "health/"]
)
def test_health(browser, live_server, uri):
    """проверка работы страницы /статус-сервера"""
    url = str(live_server.url / uri)
    browser.visit(url)
    expected_text: str = "сервер работает"
    elements = browser.find_by_xpath(f"//*[contains(text(), '{expected_text}')]")
    assert elements, browser.page_source
