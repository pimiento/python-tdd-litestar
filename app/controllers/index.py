from litestar import Controller, Request, get
from litestar.params import FromPath, FromQuery
from litestar.response import Redirect, Template


class IndexController(Controller):

    @get(path=["/", ""], name="index")
    async def home_page(self, request: Request) -> Template:
        flash = request.session.pop("flash", {})
        errors = flash.get("errors", {})
        return Template("lists/index.html", context={"errors": errors})

    @get("/lang/{lang:str}", name="set_locale")
    async def set_locale(
        self, lang: FromPath[str], next: FromQuery[str] = "/"
    ) -> Redirect:
        response = Redirect(path=next)
        response.set_cookie(
            "locale", lang, path="/", max_age=60 * 60 * 24 * 365, samesite="lax"
        )
        return response
