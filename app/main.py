from litestar import Litestar, Response, get

from controllers import HealthController, ListsController

app = Litestar(route_handlers=[HealthController, ListsController])
