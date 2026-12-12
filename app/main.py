import os
from pathlib import Path

from advanced_alchemy.extensions.litestar import (SQLAlchemyAsyncConfig,
                                                  SQLAlchemyPlugin)
from litestar import Litestar
from litestar.config.csrf import CSRFConfig
from litestar.logging import LoggingConfig
from litestar.plugins.jinja import JinjaTemplateEngine
from litestar.template.config import TemplateConfig

from controllers import HealthController, ListsController
from db import Base
from db.config import get_database_url

BASE_DIR: Path = Path(__file__).resolve().parents[1]
APP_DIR: Path = BASE_DIR / "app"
TEMPLATES_DIR: Path = APP_DIR / "templates"

DEBUG_FLAG = os.getenv("DEBUG_FLAG", "").lower() in ("true", "1", "yes")

logging_config = LoggingConfig(
    root={"level": "DEBUG" if DEBUG_FLAG else "INFO", "handlers": ["queue_listener"]},
    formatters={
        "standard": {"format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s"}
    },
    log_exceptions="always",
    loggers={
        "sqlalchemy.engine": {
            "level": "INFO",
            "handlers": ["queue_listener"],
            "propagate": False,
        },
    },
)

csrf_config = CSRFConfig(secret="rMA9mwyJ1tDgYkZV75Glpk57roJwelY2stuXhv61zZhd0ctQ")
template_engine = JinjaTemplateEngine
template_config: TemplateConfig = TemplateConfig(
    directory=TEMPLATES_DIR,
    engine=template_engine,
)

# Плагин advanced-alchemy создаёт async-engine по URL из APP_ENV/TEST_DB_URL
# и регистрирует зависимости `db_session` / `db_engine` для Litestar.
# Благодаря этому SQLAlchemyAsyncRepository (см. `db.todo.TodoRepository`)
# получает сессию, подключённую к PostgreSQL.
db_config = SQLAlchemyAsyncConfig(
    connection_string=get_database_url(),
    metadata=Base.metadata,
    create_all=False,
)
db_plugin = SQLAlchemyPlugin(config=db_config)

app = Litestar(
    route_handlers=[HealthController, ListsController],
    plugins=[db_plugin],
    csrf_config=csrf_config,
    logging_config=logging_config,
    template_config=template_config,
    debug=DEBUG_FLAG,
)
