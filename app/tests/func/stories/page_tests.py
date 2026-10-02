from main import app
from pytest_bdd import given, parsers, scenarios, then, when

scenarios("../")


@given(
    parsers.parse("я захожу на страницу {page_name}"),
)
def get_page(browser, url_for, page_name: str):
    """заходим по адресу page_name"""
    browser.visit(url_for(page_name))


@given(
    parsers.parse(
        "я захожу на страницу {page_name} с параметром {param_name}={param_value}"
    ),
)
def get_page(browser, url_for, page_name: str, param_name: str, param_value: str):
    """заходим по адресу page_name + param"""
    browser.visit(url_for(page_name, **{param_name: param_value}))


@then(parsers.parse("я вижу в заголовке {expected_text}"))
def check_title(browser, expected_text: str):
    """проверяем что в title есть искомый текст"""
    assert expected_text in browser.title


@then(parsers.parse("я вижу в заголовке {expected_text} без кавычек"))
def check_quoted_title(browser, expected_text: str):
    """проверяем что в title есть искомый текст но без учёта кавычек"""
    clean_text = expected_text.replace('"', "").replace("'", "")
    assert clean_text in browser.title


@then(parsers.parse("я вижу на странице {expected_text}"))
def check_text(browser, expected_text: str):
    """проверяем что на странице есть искомый текст"""
    assert browser.is_text_present(expected_text), browser.html


@then(parsers.parse("я вижу на странице {expected_text} без кавычек"))
def check_quoted_text(browser, expected_text: str):
    """проверяем что на странице есть искомый текст но без учёта кавычек"""
    clean_text = expected_text.replace('"', "").replace("'", "")
    assert browser.is_text_present(clean_text), browser.html
