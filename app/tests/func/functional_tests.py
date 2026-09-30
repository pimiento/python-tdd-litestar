import pytest


def test_index(browser, live_server):
    """тест, что главная страница отдаёт ожидаемый ответ"""
    url: str = str(live_server.url)
    browser.visit(url)
    assert "Congratulations!" in browser.title
