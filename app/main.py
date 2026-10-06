from pathlib import Path

from litestar import Litestar, Response, get
from litestar.plugins.jinja import JinjaTemplateEngine
from litestar.template.config import TemplateConfig

from controllers import HealthController, ListsController

BASE_DIR: Path = Path(__file__).resolve().parents[1]
APP_DIR: Path = BASE_DIR / "app"
TEMPLATES_DIR: Path = APP_DIR / "templates"


template_engine = JinjaTemplateEngine
template_config: TemplateConfig = TemplateConfig(
    directory=TEMPLATES_DIR,
    engine=template_engine,
)
app = Litestar(
    route_handlers=[HealthController, ListsController],
    template_config=template_config,
)
