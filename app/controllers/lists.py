from litestar import Controller, MediaType, get
from litestar.response import Response


class ListsController(Controller):

    @get(path=["/", ""], name="index", media_type=MediaType.HTML)
    async def home_page(self) -> Response:
        return Response(content="""
        <html>
        <head>
        <title>To-Do lists</title>
        </head>
        <body>
        <h1>To-Do</h1>
        <input id="id_new_item" placeholder="Введите to-do элемент" />
        </body>
        </html>
        """.strip())
