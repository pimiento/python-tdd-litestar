from litestar import Controller, MediaType, get
from litestar.response import Template


class ListsController(Controller):

    @get(path=["/", ""], name="index")
    async def home_page(self) -> Template:
        return Template("lists/index.html")
