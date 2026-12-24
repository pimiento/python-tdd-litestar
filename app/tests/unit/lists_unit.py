import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from controllers import ListsController
from db import List, ListRepository, Todo, TodoRepository
from httpx import AsyncClient
from litestar.response import Template


async def get_todos(todo_repository):
    return [t.text for t in await todo_repository.get_many()]


@pytest.fixture(scope="function")
async def todo_repository(async_session) -> TodoRepository:
    return TodoRepository(session=async_session)


@pytest.fixture(scope="function")
async def list_repository(async_session) -> ListRepository:
    return ListRepository(session=async_session)


async def test_renders_input(home_page_soup):
    input = home_page_soup.find("input", attrs={"name": "item_text"})
    assert input, home_page_soup.html


async def test_renders_form(home_page_soup, new_item_page_url):
    form = home_page_soup.find("form", id="id_new_item_form")
    assert form
    expected_action = urlsplit(new_item_page_url).path
    assert form["action"] == expected_action, form.get("action")
    assert form.get("method", "").upper() == "POST"


async def test_displays_only_items_for_that_list(
    abadclient,
    url_for,
    todo_repository: TodoRepository,
    list_repository: ListRepository,
    rand_text,
):
    correct_list = await list_repository.add(List())
    obj1 = await todo_repository.add(Todo(text=rand_text(), todo_list=correct_list))
    obj2 = await todo_repository.add(Todo(text=rand_text(), todo_list=correct_list))
    other_list = await list_repository.add(List())
    obj3 = await todo_repository.add(Todo(text=rand_text(), todo_list=other_list))

    response = await abadclient.get(url_for("lists", list_id=correct_list.id))
    assert obj1.text in response.text
    assert obj2.text in response.text
    assert obj3.text not in response.text


async def test_uses_list_template(todo_repository: TodoRepository):
    """Вью lists_page должно рендерить шаблон списка to-do."""
    controller = ListsController(owner=None)
    # Litestar оборачивает метод в обработчик маршрута; исходная функция — .fn
    view = ListsController.lists_page.fn
    response = await view(
        self=controller,
        request=SimpleNamespace(session={}),
        list_id=uuid.uuid4(),
        todo_repository=todo_repository,
    )
    assert isinstance(response, Template)
    assert response.template_name == "lists/lists.html"


async def test_can_save_a_POST_request_to_an_existing_list(
    list_repository: ListRepository,
    todo_repository: TodoRepository,
    aclient: AsyncClient,
    url_for,
    rand_text,
):
    _ = await list_repository.add(List())
    correct_list = await list_repository.add(List())

    item_text = rand_text()
    await aclient.post(
        url_for("add_item_to_list", list_id=correct_list.id),
        data={"item_text": item_text},
    )

    assert (await todo_repository.count()) == 1
    new_item = await todo_repository.get_one()
    assert new_item.text == item_text
    assert new_item.todo_list == correct_list


async def test_redirects_to_list_view(
    list_repository: ListRepository,
    aclient,
    url_for,
    rand_text,
    status_code,
):
    _ = await list_repository.add(List())
    correct_list = await list_repository.add(List())

    response = await aclient.post(
        url_for("add_item_to_list", list_id=correct_list.id),
        data={"item_text": rand_text()},
        follow_redirects=False,
    )
    assert response.status_code == status_code.HTTP_302_FOUND
    assert "Location" in response.headers
    redirect_url: str = response.headers["Location"]
    assert redirect_url == url_for("lists", list_id=correct_list.id)
