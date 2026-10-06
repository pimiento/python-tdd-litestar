import pytest
from bs4 import BeautifulSoup


@pytest.fixture(scope="session")
async def home_page_url(url_for) -> str:
    return url_for("index")


@pytest.fixture(scope="module")
async def home_page_html(aclient, home_page_url) -> str:
    response = await aclient.get(home_page_url)
    return response.content.decode("utf8")


@pytest.fixture(scope="module")
async def home_page_soup(home_page_html) -> BeautifulSoup:
    return BeautifulSoup(home_page_html, "html.parser")


async def test_home_page_starts_with_html(home_page_html):
    assert home_page_html.lstrip().startswith("<html>")


async def test_home_page_ends_with_html(home_page_html):
    assert home_page_html.rstrip().endswith("</html>")


async def test_home_page_contains_title(home_page_soup):
    title = home_page_soup.find("title")
    assert title
    assert "To-Do lists" == title.text


async def test_renders_input(home_page_soup):
    input = home_page_soup.find("input", attrs={"name": "item_text"})
    assert input, home_page_soup.html


async def test_renders_form(home_page_soup):
    form = home_page_soup.find("form", id="id_new_item_form")
    assert form
    assert form.get("method", "").upper() == "POST"


async def test_form_csrf(_aclient, home_page_url):
    response = await _aclient.get(home_page_url)
    # Ищем первую csrftoken-куку вручную, чтобы обойти CookieConflict
    csrf: str = _aclient.cookies.get("csrftoken", "")
    assert csrf


async def test_post_csrf_403(aclient, home_page_url):
    result = await aclient.post(home_page_url, headers={})
    assert result.status_code == 403
