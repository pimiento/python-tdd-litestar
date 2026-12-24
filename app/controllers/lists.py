from typing import Annotated
from uuid import UUID

from db.list import List, ListRepository
from db.todo import Todo, TodoReadDTO, TodoRepository, TodoWrite
from litestar import Controller, Request, get, post
from litestar.datastructures import FormMultiDict
from litestar.di import NamedDependency, Provide
from litestar.enums import RequestEncodingType
from litestar.params import Body, FromPath, URLEncodedBody
from litestar.response import Redirect, Template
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

    async def get_todos(
        self,
        list_id: UUID,
        todo_repository: NamedDependency[TodoRepository],
        errors: dict[str, str] | None,
    ) -> Template:
        items: list[Todo] = await todo_repository.get_many(
            list_id=list_id, order_by=("id", False)
        )
        if errors is None:
            errors = {}
        return Template(
            "lists/lists.html",
            context={"items": items, "list_id": list_id, "errors": errors},
        )

    @get(
        path=["/{list_id:uuid}/", "/{list_id:uuid}"],
        name="lists",
    )
    async def lists_page(
        self,
        request: Request,
        list_id: FromPath[UUID],
        todo_repository: NamedDependency[TodoRepository],
    ) -> Template:
        flash = request.session.pop("flash", {})
        return await self.get_todos(
            list_id, todo_repository, errors=flash.get("errors")
        )

    @post(
        path=["/{list_id:uuid}/add_item/", "/{list_id:uuid}/add_item"],
        name="add_item_to_list",
    )
    async def add_item_to_page(
        self,
        request: Request,
        list_id: FromPath[UUID],
        todo_repository: NamedDependency[TodoRepository],
        data: Annotated[TodoWrite, Body(media_type=RequestEncodingType.URL_ENCODED)],
    ) -> Redirect:
        if not (errors := data.validate()):
            await todo_repository.add(
                Todo(text=data.cleaned_text, list_id=list_id), auto_commit=True
            )
        request.session["flash"] = {"errors": errors}
        return Redirect(request.url_for("lists", list_id=list_id))

    @post(path=["/new/", "/new"], name="post_new_item")
    async def new_item(
        self,
        request: Request,
        data: Annotated[TodoWrite, Body(media_type=RequestEncodingType.URL_ENCODED)],
        todo_repository: NamedDependency[TodoRepository],
        list_repository: NamedDependency[ListRepository],
    ) -> Redirect:
        if not (errors := data.validate()):
            nulist = await list_repository.add(List())
            await todo_repository.add(
                Todo(text=data.cleaned_text, list_id=nulist.id), auto_commit=True
            )
            return Redirect(request.url_for("lists", list_id=nulist.id))
        request.session["flash"] = {"errors": errors}
        return Redirect(request.url_for("index"))
