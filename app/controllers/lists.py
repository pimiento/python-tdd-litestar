from uuid import UUID

from db import List, ListRepository, Todo, TodoRepository
from litestar import Controller, Request, get, post
from litestar.datastructures import FormMultiDict
from litestar.di import NamedDependency, Provide
from litestar.params import FromPath, URLEncodedBody
from litestar.response import Redirect, Template
from models.todo import TodoWriteDTO
from sqlalchemy.ext.asyncio import AsyncSession


# Функция-провайдер для репозитория
async def provide_todo_repository(
    db_session: NamedDependency[AsyncSession],
) -> TodoRepository:
    return TodoRepository(session=db_session)


async def provide_list_repository(
    db_session: NamedDependency[AsyncSession],
) -> ListRepository:
    return ListRepository(session=db_session)


class ListsController(Controller):

    path: str = "/lists"
    dependencies = {
        "todo_repository": Provide(provide_todo_repository),
        "list_repository": Provide(provide_list_repository),
    }

    @get(
        path=["/{list_id:uuid}/", "/{list_id:uuid}"],
        name="lists",
    )
    async def lists_page(
        self, list_id: FromPath[UUID], todo_repository: NamedDependency[TodoRepository]
    ) -> Template:
        items: list[Todo] = await todo_repository.get_many(list_id=list_id, order_by=("id", False))
        return Template(
            "lists/lists.html", context={"items": items, "list_id": list_id}
        )

    @post(
        path=["/{list_id:uuid}/add_item/", "/{list_id:uuid}/add_item"],
        name="add_item_to_list",
        dto=TodoWriteDTO,
    )
    async def add_item_to_page(
        self,
        request: Request,
        list_id: FromPath[UUID],
        todo_repository: NamedDependency[TodoRepository],
        data: URLEncodedBody[Todo],
    ) -> Redirect:
        await todo_repository.add(
            Todo(text=data.text, list_id=list_id), auto_commit=True
        )
        return Redirect(request.url_for("lists", list_id=list_id))

    @post(path=["/new/", "/new"], name="post_new_item", dto=TodoWriteDTO)
    async def new_item(
        self,
        request: Request,
        data: URLEncodedBody[Todo],
        todo_repository: NamedDependency[TodoRepository],
        list_repository: NamedDependency[ListRepository],
    ) -> Redirect:
        nulist = await list_repository.add(List())
        todo = Todo(text=data.text, todo_list=nulist)
        await todo_repository.add(todo, auto_commit=True)
        return Redirect(request.url_for("lists", list_id=nulist.id))
