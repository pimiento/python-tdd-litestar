from litestar import Litestar, Response, get

from controllers import HealthController


@get(path="", name="index")
async def index() -> Response:
    """Возвращает минимальную главную страницу"""
    html = "<html><head><title>Congratulations!</title></head></html>"
    return Response(content=html, media_type="text/html")


app = Litestar(route_handlers=[HealthController, index])
