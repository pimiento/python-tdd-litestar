from collections.abc import AsyncIterator

import pytest
from controllers import ListsController
from db import Todo, TodoRepository, List, ListRepository
from litestar.response import Template


async def get_todos(todo_repository):
    return [t.text for t in await todo_repository.get_many()]


@pytest.fixture(scope="function")
async def todo_repository(async_session) -> TodoRepository:
    return TodoRepository(session=async_session)


@pytest.fixture(scope="function")
async def list_repository(async_session) -> ListRepository:
    return ListRepository(session=async_session)


async def test_renders_form(home_page_soup):
    form = home_page_soup.find("form", id="id_new_item_form")
    assert form
    assert form.get("method", "").upper() == "POST"


async def test_displays_all_list_items(
    abadclient, lists_page_url: str, todo_repository: TodoRepository, list_repository: ListRepository, rand_text
):
    mylist = await list_repository.add(List())
    dto1 = Todo(text=rand_text(), todo_list=mylist)
    dto2 = Todo(text=rand_text(), todo_list=mylist)
    await todo_repository.add(dto1)
    await todo_repository.add(dto2)

    response = await abadclient.get(lists_page_url)
    assert dto1.text in response.text
    assert dto2.text in response.text


async def test_uses_list_template(todo_repository: TodoRepository):
    """Вью lists_page должно рендерить шаблон списка to-do."""
    controller = ListsController(owner=None)
    # Litestar оборачивает метод в обработчик маршрута; исходная функция — .fn
    view = ListsController.lists_page.fn
    response = await view(controller, todo_repository)
    assert isinstance(response, Template)
    assert response.template_name == "lists/lists.html"
