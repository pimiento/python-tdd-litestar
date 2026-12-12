from collections.abc import AsyncIterator

import pytest
from db.todo import Todo, TodoRepository
from models.todo import TodoWriteDTO


async def get_todos(todo_repository):
    return [t.text for t in await todo_repository.get_many()]


@pytest.fixture(scope="function")
async def todo_repository(async_session) -> TodoRepository:
    return TodoRepository(session=async_session)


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


async def test_form_csrf(abadclient, home_page_url):
    _ = await abadclient.get(home_page_url)
    # Ищем первую csrftoken-куку вручную, чтобы обойти CookieConflict
    csrf: str = abadclient.cookies.get("csrftoken", "")
    assert csrf


async def test_post_csrf_403(abadclient, home_page_url):
    result = await abadclient.post(home_page_url, headers={})
    assert result.status_code == 403


async def test_two_saves_create_two_rows(todo_repository: TodoRepository, rand_text):
    dto1 = Todo(text=rand_text())
    dto2 = Todo(text=rand_text())

    obj1 = await todo_repository.add(dto1)
    obj2 = await todo_repository.add(dto2)

    assert obj1.id != obj2.id

    rows = await todo_repository.list()
    assert len(rows) == 2, await get_todos(todo_repository)
    assert rows[0].text == dto1.text
    assert rows[1].text == dto2.text

    # Бонус: репозиторий умеет и счётчик
    assert await todo_repository.count() == 2


async def test_can_save_a_POST_request(
    aclient, home_page_url: str, rand_text, todo_repository: TodoRepository
):
    item_text = rand_text()
    assert await todo_repository.count() == 0, await get_todos(todo_repository)
    response = await aclient.post(home_page_url, data={"item_text": item_text})
    assert await todo_repository.count() == 1, await get_todos(todo_repository)
    new_item: Todo = await todo_repository.get_one_or_none()
    assert new_item.text == item_text
    assert item_text in response.text


async def test_redirects_after_POST(aclient, home_page_url, status_code, rand_text):
    item_text = rand_text()
    response = await aclient.post(
        home_page_url, data={"item_text": item_text}, follow_redirects=False
    )
    assert response.status_code == status_code.HTTP_302_FOUND
    assert "Location" in response.headers
    redirect_url: str = response.headers["Location"]
    assert redirect_url == home_page_url


async def test_only_saves_items_when_necessary(
    abadclient, home_page_url: str, todo_repository: TodoRepository
):
    await abadclient.get(home_page_url)
    assert await todo_repository.count() == 0, await get_todos(todo_repository)


async def test_displays_all_list_items(
    abadclient, home_page_url: str, todo_repository: TodoRepository, rand_text
):
    dto1 = Todo(text=rand_text())
    dto2 = Todo(text=rand_text())
    await todo_repository.add(dto1)
    await todo_repository.add(dto2)

    response = await abadclient.get(home_page_url)
    assert dto1.text in response.text
    assert dto2.text in response.text
