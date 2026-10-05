import pytest


@pytest.fixture(scope="module")
async def home_page_html(aclient, url_for) -> str:
    home_page_url: str = url_for("index")
    response = await aclient.get(home_page_url)
    return response.content.decode("utf8")


async def test_home_page_starts_with_html(home_page_html):
    assert home_page_html.startswith("<html>")


async def test_home_page_ends_with_html(home_page_html):
    assert home_page_html.endswith("</html>")


async def test_home_page_contains_title(home_page_html):
    assert "<title>To-Do lists</title>" in home_page_html
