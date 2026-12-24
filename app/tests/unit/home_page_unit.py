from collections.abc import AsyncIterator
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from controllers import IndexController, ListsController
from db.list import List, ListRepository
from db.todo import Todo, TodoRepository
from litestar.response import Template


async def get_todos(todo_repository):
    return [t.text for t in await todo_repository.get_many()]


@pytest.fixture(scope="function")
async def todo_repository(async_session) -> TodoRepository:
    return TodoRepository(session=async_session)


@pytest.fixture(scope="function")
async def list_repository(async_session) -> ListRepository:
    return ListRepository(session=async_session)


async def test_home_page_contains_title(home_page_soup):
    title = home_page_soup.find("title")
    assert title
    assert "списки To-Do" == title.text


async def test_renders_input(home_page_soup):
    input = home_page_soup.find("input", attrs={"name": "item_text"})
    assert input, home_page_soup.html


async def test_renders_form(home_page_soup, new_item_page_url):
    form = home_page_soup.find("form", id="id_new_item_form")
    assert form
    expected_action = urlsplit(new_item_page_url).path
    assert form["action"] == expected_action, form.get("action")
    assert form.get("method", "").upper() == "POST"


async def test_uses_index_template():
    controller = IndexController(owner=None)
    view = IndexController.home_page.fn
    response = await view(
        self=controller,
        request=SimpleNamespace(session={}),
    )
    assert isinstance(response, Template)
    assert response.template_name == "lists/index.html"


async def test_form_csrf(abadclient, home_page_url):
    _ = await abadclient.get(home_page_url)
    # Ищем первую csrftoken-куку вручную, чтобы обойти CookieConflict
    csrf: str = abadclient.cookies.get("csrftoken", "")
    assert csrf


async def test_post_csrf_403(abadclient, url_for):
    result = await abadclient.post(url_for("post_new_item"), headers={})
    assert result.status_code == 403


async def test_two_saves_create_two_rows(
    list_repository: ListRepository, todo_repository: TodoRepository, rand_text
):
    mylist = await list_repository.add(List())

    # Создаём и сохраняем по одному: присвоение todo_list=mylist сразу
    # кладёт Todo в mylist.todos (back_populates). Если держать в коллекции
    # ещё не добавленный в сессию объект, flush первого Todo споткнётся о
    # него с SAWarning «not in session, add operation along 'List.todos'…».
    dto1 = Todo(text=rand_text(), todo_list=mylist)
    obj1 = await todo_repository.add(dto1)

    dto2 = Todo(text=rand_text(), todo_list=mylist)
    obj2 = await todo_repository.add(dto2)

    saved_list = await list_repository.get_one_or_none()
    assert saved_list.id == mylist.id

    assert obj1.id != obj2.id

    rows = await todo_repository.list()
    assert len(rows) == 2, await get_todos(todo_repository)
    assert rows[0].text == dto1.text
    assert rows[0].todo_list == mylist
    assert rows[1].text == dto2.text
    assert rows[1].todo_list == mylist

    # Бонус: репозиторий умеет и счётчик
    assert await todo_repository.count() == 2


async def test_can_save_a_POST_request(
    aclient, new_item_page_url: str, rand_text, todo_repository: TodoRepository
):
    item_text = rand_text()
    assert await todo_repository.count() == 0, await get_todos(todo_repository)
    response = await aclient.post(new_item_page_url, data={"item_text": item_text})
    assert await todo_repository.count() == 1, await get_todos(todo_repository)
    new_item: Todo = await todo_repository.get_one_or_none()
    assert new_item.text == item_text
    assert item_text in response.text


async def test_redirects_after_POST(
    aclient,
    url_for,
    new_item_page_url: str,
    status_code,
    rand_text,
    list_repository: ListRepository,
):
    item_text = rand_text()
    response = await aclient.post(
        new_item_page_url, data={"item_text": item_text}, follow_redirects=False
    )
    assert response.status_code == status_code.HTTP_302_FOUND
    assert "Location" in response.headers
    redirect_url: str = response.headers["Location"]
    new_list = await list_repository.get_one()
    assert redirect_url == url_for("lists", list_id=new_list.id)


async def test_only_saves_items_when_necessary(
    abadclient, home_page_url: str, todo_repository: TodoRepository
):
    await abadclient.get(home_page_url)
    assert await todo_repository.count() == 0, await get_todos(todo_repository)
