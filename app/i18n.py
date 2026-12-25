import gettext
from contextvars import ContextVar
from pathlib import Path

from litestar.connection import Request
from litestar.enums import ScopeType
from litestar.middleware import ASGIMiddleware
from litestar.types import ASGIApp, Receive, Scope, Send

from config import LOCALES_DIR

LOCALES = ("ru", "en")
DEFAULT_LOCALE = "ru"

_catalogs: dict[str, gettext.NullTranslations] = {}
_null = gettext.NullTranslations()  # fallback, пока middleware не отработал


_catalogs: dict[str, gettext.NullTranslations] = {}
_catalog_mtimes: dict[str, float] = {}


def get_translator(locale: str) -> gettext.NullTranslations:
    mo = LOCALES_DIR / locale / "LC_MESSAGES" / "messages.mo"
    mtime = mo.stat().st_mtime if mo.exists() else 0.0
    if locale not in _catalogs or _catalog_mtimes.get(locale) != mtime:
        _catalogs[locale] = gettext.translation(
            "messages",
            localedir=LOCALES_DIR,
            languages=[locale],
            fallback=True,
        )
        _catalog_mtimes[locale] = mtime
    return _catalogs[locale]


_current: ContextVar[gettext.NullTranslations] = ContextVar(
    "translations",
    default=_null,
)
_current_locale: ContextVar[str] = ContextVar("locale", default=DEFAULT_LOCALE)


def locale() -> str:
    """Текущий язык — для шаблонов вида {{ locale() }}."""
    return _current_locale.get()


def resolve_locale(request: Request) -> str:
    cookie = request.cookies.get("locale")
    print("LOCALES: ", LOCALES)
    print("COOKIE: ", cookie)
    if cookie in LOCALES:
        return cookie
    print("PARAM: ", request.query_params.get("lang"))
    if request.query_params.get("lang") in LOCALES:
        return request.query_params["lang"]
    header = request.headers.get("accept-language", "")
    print("HEADER: ", header)
    for part in header.split(","):
        code = part.split(";")[0].strip().split("-")[0]
        if code in LOCALES:
            return code
    return DEFAULT_LOCALE


class LocaleMiddleware(ASGIMiddleware):
    scopes = {ScopeType.HTTP}

    async def handle(
        self, scope: Scope, receive: Receive, send: Send, next_app: ASGIApp
    ) -> None:
        locale = resolve_locale(Request(scope))
        _current_locale.set(locale)
        _current.set(get_translator(locale))
        await next_app(scope, receive, send)
