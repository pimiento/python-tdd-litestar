from litestar import Controller, Request, get
from litestar.response import Template


class IndexController(Controller):

    @get(path=["/", ""], name="index")
    async def home_page(self, request: Request) -> Template:
        flash = request.session.pop("flash", {})
        errors = flash.get("errors", {})
        return Template("lists/index.html", context={"errors": errors})
