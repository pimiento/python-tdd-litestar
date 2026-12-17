import os
from pathlib import Path

from advanced_alchemy.config import AsyncSessionConfig
from advanced_alchemy.extensions.litestar import (SQLAlchemyAsyncConfig,
                                                  SQLAlchemyPlugin)
from litestar import Litestar, MediaType, get
from litestar.config.csrf import CSRFConfig
from litestar.di import Provide
from litestar.logging import LoggingConfig
from litestar.plugins.jinja import JinjaTemplateEngine
from litestar.response import Redirect
from litestar.static_files import create_static_files_router
from litestar.template.config import TemplateConfig

from controllers import HealthController, IndexController, ListsController
from db.base import Base
from db.config import get_database_url

BASE_DIR: Path = Path(__file__).resolve().parents[1]
APP_DIR: Path = BASE_DIR / "app"
TEMPLATES_DIR: Path = APP_DIR / "templates"
STATIC_DIR: Path = APP_DIR / "static"

# Уровень логирования всего дерева логгеров ``sqlalchemy`` (и драйвера
# ``aiosqlite``). SQLAlchemy пишет сами SQL-запросы на уровне INFO, события
# пула соединений — на DEBUG, а aiosqlite — свои операции на DEBUG.
# По умолчанию «глушим» этот шум, чтобы прогон тестов не тонул в логах.
# Включить можно переменной окружения:
#   SQLALCHEMY_LOG_LEVEL=INFO  just unit / just f
#   SQLALCHEMY_LOG_LEVEL=DEBUG just unit / just f
SQLALCHEMY_LOG_LEVEL = os.getenv("SQLALCHEMY_LOG_LEVEL", "WARNING").upper()
DEBUG_FLAG = os.getenv("DEBUG_FLAG", "").lower() in ("true", "1", "yes")
CSRF_SECRET = "rMA9mwyJ1tDgYkZV75Glpk57roJwelY2stuXhv61zZhd0ctQ"


@get("/favicon.ico", name="favicon", media_type=MediaType.HTML, exclude_from_csrf=True)
async def favicon() -> Redirect:
    """Браузеры по умолчанию запрашивают /favicon.ico в корне — перенаправляем
    на реальный файл, отдаваемый из /static."""
    return Redirect(path="/static/favicon.ico")


def create_app(db_session_provider=None) -> Litestar:
    logging_config = LoggingConfig(
        root={
            "level": "DEBUG" if DEBUG_FLAG else "INFO",
            "handlers": ["queue_listener"],
        },
        formatters={
            "standard": {
                "format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
            }
        },
        log_exceptions="always",
        loggers={
            "sqlalchemy": {
                "level": SQLALCHEMY_LOG_LEVEL,
                "handlers": ["queue_listener"],
                "propagate": False,
            },
            # aiosqlite на уровне DEBUG пишет «executing …»/«operation …
            # completed» на каждый вызов. Это не поддерево sqlalchemy, поэтому
            # глушим его тем же флагом отдельно.
            "aiosqlite": {
                "level": SQLALCHEMY_LOG_LEVEL,
                "handlers": ["queue_listener"],
                "propagate": False,
            },
        },
    )

    csrf_config = CSRFConfig(secret=CSRF_SECRET)
    template_engine = JinjaTemplateEngine
    template_config: TemplateConfig = TemplateConfig(
        directory=TEMPLATES_DIR,
        engine=template_engine,
    )
    app_kwargs = dict(
        route_handlers=[
            IndexController,
            HealthController,
            ListsController,
            favicon,
            create_static_files_router(path="/static", directories=[STATIC_DIR]),
        ],
        csrf_config=csrf_config,
        logging_config=logging_config,
        template_config=template_config,
        debug=DEBUG_FLAG,
    )
    if db_session_provider is not None:
        app = Litestar(
            **app_kwargs,
            dependencies={
                "db_session": Provide(db_session_provider, sync_to_thread=False),
            },
        )
    else:
        # Боевой режим — используем плагин
        db_config = SQLAlchemyAsyncConfig(
            connection_string=get_database_url(),
            metadata=Base.metadata,
            create_all=False,
            session_config=AsyncSessionConfig(expire_on_commit=False),
        )
        db_plugin = SQLAlchemyPlugin(config=db_config)

        app = Litestar(
            **app_kwargs,
            plugins=[db_plugin],
        )

    return app


app = create_app()
