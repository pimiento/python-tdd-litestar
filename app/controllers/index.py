from litestar import Controller, get
from litestar.response import Template


class IndexController(Controller):

    @get(path=["/", ""], name="index")
    async def home_page(self) -> Template:
        return Template("lists/index.html")
