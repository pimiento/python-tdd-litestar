from db.todo import Todo, TodoRepository
from litestar import Controller, Request, get, post
from litestar.datastructures import FormMultiDict
from litestar.di import NamedDependency, Provide
from litestar.params import URLEncodedBody
from litestar.response import Redirect, Template
from models.todo import TodoWriteDTO
from sqlalchemy.ext.asyncio import AsyncSession


# Функция-провайдер для репозитория
async def provide_todo_repository(
    db_session: NamedDependency[AsyncSession],
) -> TodoRepository:
    return TodoRepository(session=db_session)


class ListsController(Controller):

    dependencies = {"todo_repository": Provide(provide_todo_repository)}

    @get(path=["/", ""], name="index")
    async def home_page(
        self, todo_repository: NamedDependency[TodoRepository]
    ) -> Template:
        return Template("lists/index.html")

    @get(path=["/lists/the-only-list-in-the-world/"], name="lists")
    async def lists_page(
        self, todo_repository: NamedDependency[TodoRepository]
    ) -> Template:
        items: list[Todo] = await todo_repository.get_many()
        return Template("lists/lists.html", context={"items": items})

    @post(path=["/", ""], name="post_new_item", dto=TodoWriteDTO)
    async def new_item(
        self,
        request: Request,
        data: URLEncodedBody[Todo],
        todo_repository: NamedDependency[TodoRepository],
    ) -> Redirect:
        todo = Todo(text=data.text)
        await todo_repository.add(todo, auto_commit=True)
        return Redirect(request.url_for("lists"))
