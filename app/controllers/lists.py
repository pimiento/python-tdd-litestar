from litestar import Controller, Request, get, post
from litestar.datastructures import FormMultiDict
from litestar.response import Redirect, Template
from models.todo import TodoItem


@post("/add-item")
async def add_item(data: FormMultiDict) -> Redirect:
    item_text = data.get("item_text")
    # ... здесь можно что-то сделать с item_text, например, сохранить в БД ...
    return Redirect(path="/")


class ListsController(Controller):

    @get(path=["/", ""], name="index")
    async def home_page(self) -> Template:
        return Template("lists/index.html")

    @post(path=["/", ""], name="post_new_item")
    async def new_item(self, request: Request, data: TodoItem) -> Redirect:
        return Redirect(request.url_for("index"))
