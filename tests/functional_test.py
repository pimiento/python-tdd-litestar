import math
import time

import httpx
import pytest
from rich.progress import track
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC


def get_page(browser, url) -> WebElement:
    # Edith has heard about a cool new online to-do app.
    # She goes to check out its homepage
    browser.get(url)
    return browser


def waiter(maxn: float, freq: float, desc: str):
    assert freq < maxn, f"{maxn} / {freq}"
    return track(range(math.ceil(maxn / freq)), description=desc)


def wait_submit_reload(finder: callable) -> None:
    freq = 0.01
    for _ in waiter(0.1, freq, "Ожидаем начала перезагрузки страницы"):
        try:
            finder()
        except AssertionError, WebDriverException:
            return
        time.sleep(freq)


def input_todo(page: WebElement, text: str) -> None:
    box_id = "id_new_item"
    inputbox = try_find_element(page, By.ID, box_id)
    assert inputbox.get_attribute("placeholder") == "Enter a to-do item"
    inputbox.send_keys(text)
    inputbox.submit()
    wait_submit_reload(lambda: page.find_element(By.ID, box_id))


def try_find_element(
    head: WebElement, by: str, value: str, plural: bool = False
) -> WebElement | list[WebElement]:
    max_wait = 5
    freq = 0.05
    for _ in waiter(max_wait, freq, f"Ожидаем появление элемента {by} = {value}"):
        try:
            if plural:
                result = head.find_elements(by, value)
            else:
                result = head.find_element(by, value)
        except AssertionError, WebDriverException:
            time.sleep(freq)
            continue
        return result
    raise WebDriverException(f"Not found element {by} = {value}")


def try_find_elements(head: WebElement, by: str, value: str) -> list[WebElement]:
    return try_find_element(head, by, value, True)


@pytest.mark.func
def test_healthcheck(live_server):
    health_page = httpx.get(f"{live_server.url}/health")
    assert "ok" in health_page.json()


@pytest.mark.func
def test_home_page_is_to_do_page(live_server, browser):
    # She notices the page title and header mention to-do lists
    home_page = get_page(browser, live_server.url)
    assert "To-Do" in home_page.title
    header_text = try_find_element(home_page, By.TAG_NAME, "h1").text
    assert "To-Do" in header_text


def assert_row_in_table(page: WebElement, row_text: str, reason: str | None = None):
    table_id = "id_list_table"
    table = try_find_element(page, By.ID, table_id)
    rows = try_find_elements(table, By.TAG_NAME, "tr")
    rows = [row.text for row in rows]
    if reason is not None:
        assert row_text in rows, reason
    else:
        assert row_text in rows


@pytest.mark.func
def test_can_start_a_todo_list(live_server, browser):
    home_page = get_page(browser, live_server.url)
    # She is invited to enter a to-do item straight away

    # She types "Buy peacock feathers" into a text box
    input_todo(home_page, "Buy peacock feathers")
    # When she hits enter, the page updates, and now the page lists
    # "1: Buy peacock feathers" as an item in a to-do list table
    assert_row_in_table(home_page, "1: Buy peacock feathers")

    # There is still a text box inviting her to add another item.
    # She enters "Use peacock feathers to make a fly"
    # (Edith is very methodical)
    input_todo(home_page, "Use peacock feathers to make a fly")
    assert_row_in_table(home_page, "2: Use peacock feathers to make a fly")


@pytest.mark.func
def test_multiple_users_can_start_lists_at_different_urls(
    live_server, browser, rand_text
):
    # Edith starts a new to-do list
    get_page(browser, live_server.url)
    input_todo(browser, text := rand_text())
    assert_row_in_table(browser, f"1: {text}", "Edith's input is missing")

    # She notices that her list has a unique URL
    edith_list_url = browser.current_url
    assert EC.url_matches(r"^/lists/.+/$"), edith_list_url

    # Now a new user, Francis, comes along to the site.

    ## We delete all the browser's cookies
    ## as a way of simulating a brand new user session
    browser.delete_all_cookies()

    # Francis visits the home page. There is no sign of Edith's list
    browser.get(live_server.url)
    page_text = browser.find_element(By.TAG_NAME, "body").text
    assert text not in page_text, page_text

    # Francis starts a new list by entering a new item. He is less
    # interesting than Edith...
    input_todo(browser, text1 := rand_text())
    assert_row_in_table(browser, f"1: {text1}", "Francis' input is missing")

    # Francis gets his own unique URL
    francis_list_url = browser.current_url
    assert EC.url_matches(r"/lists/.+"), francis_list_url
    assert edith_list_url != francis_list_url

    # Again, there is no trace of Edith's list
    page_text = browser.find_element(By.TAG_NAME, "body").text
    assert text not in page_text
    assert text1 in page_text
