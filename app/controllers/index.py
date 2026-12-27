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
        # Защита от open redirect: возвращаемся только на локальный путь.
        # Отбрасываем в "/" всё, что не начинается с "/", а также
        # protocol-relative (//…) и его обход через обратный слэш (/\…):
        # браузеры нормализуют "\" в "/", поэтому "/\evil.com" == "//evil.com".
        normalized = next.replace("\\", "/")
        if not normalized.startswith("/") or normalized.startswith("//"):
            next = "/"
        response = Redirect(path=next)
        response.set_cookie(
            "locale", lang, path="/", max_age=60 * 60 * 24 * 365, samesite="lax"
        )
        return response
