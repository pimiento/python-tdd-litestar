import urllib.parse as up

import pytest
from bs4 import BeautifulSoup

# Произвольный валидный UUID — страница списка рендерится и без записей.
LIST_ID = "11111111-1111-1111-1111-111111111111"


def _next_param(href: str) -> str:
    return up.parse_qs(up.urlparse(href).query).get("next", [""])[0]


def _lang_links(html: str) -> dict[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    return {
        a["id"].removeprefix("id_language_select_"): a["href"]
        for a in soup.select('a[id^="id_language_select_"]')
    }


@pytest.mark.parametrize(
    "page",
    [
        "/",
        f"/lists/{LIST_ID}/",
    ],
)
async def test_language_links_keep_current_page(aclient, page):
    """Ссылки ru/en несут next = текущая страница, а не жёсткий "/".

    Регресс: url_for() в Litestar заполняет только path-параметры и молча
    теряет next, из-за чего переключение языка уводило на главную.
    """
    links = _lang_links((await aclient.get(page)).text)
    assert _next_param(links["ru"]) == page
    assert _next_param(links["en"]) == page
    if page == "/":
        assert links == {"ru": "/lang/ru?next=/", "en": "/lang/en?next=/"}


@pytest.mark.parametrize(
    "page",
    [
        "/",
        f"/lists/{LIST_ID}/",
    ],
)
async def test_language_switch_redirects_back_to_same_page(aclient, page):
    """Переход по ссылке en возвращает на ту же страницу, а не на главную."""
    links = _lang_links((await aclient.get(page)).text)

    resp = await aclient.get(links["en"], follow_redirects=False)

    assert resp.status_code == 302
    location = resp.headers["location"]
    assert up.urlparse(location).path == page


@pytest.mark.parametrize(
    "evil_query",
    [
        "next=http://evil.com/",
        "next=//evil.com/",
        "next=/\\evil.com/",
        "next=%2F%2Fevil.com%2F",
        "next=",
    ],
)
async def test_set_locale_rejects_external_next(aclient, evil_query):
    """Защита от open redirect: внешний/пустой next отбрасывается в "/"."""
    resp = await aclient.get(f"/lang/en?{evil_query}", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"] == "/", (evil_query, resp.headers["location"])


@pytest.mark.parametrize(
    ("locale", "expected_locale"),
    [
        ("en", "en"),
        ("ru", "ru"),
    ],
)
async def test_set_locale_sets_cookie(aclient, locale, expected_locale):
    """Переключение языка выставляет cookie локали на корневой путь."""
    resp = await aclient.get(f"/lang/{locale}", follow_redirects=False)

    assert resp.status_code == 302

    # cookie должна быть установлена именно этим ответом
    assert "locale" in resp.cookies, resp.headers.get_list("set-cookie")

    cookie = resp.cookies["locale"]
    assert cookie == expected_locale

    # проверяем атрибуты через сырой Set-Cookie — httpx не отдаёт path/httponly в resp.cookies
    set_cookie = "; ".join(resp.headers.get_list("set-cookie"))
    assert "path=/" in set_cookie.lower(), set_cookie
