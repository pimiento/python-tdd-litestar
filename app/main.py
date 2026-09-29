from litestar import Litestar

from controllers import HealthController

app = Litestar(route_handlers=[HealthController])
