import gettext
from contextvars import ContextVar
from typing import ClassVar

from config import LOCALES_DIR
from litestar.connection import Request
from litestar.enums import ScopeType
from litestar.middleware import ASGIMiddleware
from litestar.types import ASGIApp, Receive, Scope, Send

LOCALES = ("ru", "en")
LOCALES = {"ru": "ru", "ru_RU": "ru", "en": "en", "en_US": "en", "en_GB": "en"}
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


def N_(message: str) -> str:
    """Помечает строку для извлечения переводов (аналог ``gettext_noop``).

    Возвращает строку без изменений. Нужна для строк, которые нельзя
    перевести в момент создания (нет запроса/локали), но которые нужно
    увидеть ``pybabel extract``. Фактический перевод делает ``_`` (в шаблонах,
    см. ``install_gettext_callables``) или ``gettext`` уже в момент запроса.

    Пример: ``return (False, N_("элемент списка не может быть пустым"))`` —
    ``pybabel`` извлечёт строку, а шаблон переведёт её по текущей локали.
    """
    return message


def resolve_locale(request: Request) -> str:
    cookie = request.cookies.get("locale")
    if cookie in LOCALES:
        return LOCALES[cookie]
    if request.query_params.get("lang") in LOCALES:
        return LOCALES[request.query_params["lang"]]
    header = request.headers.get("accept-language", "")
    for part in header.split(","):
        code = part.split(";")[0].strip().split("-")[0]
        if code in LOCALES:
            return LOCALES[code]
    return DEFAULT_LOCALE


class LocaleMiddleware(ASGIMiddleware):
    scopes: ClassVar[set[ScopeType]] = {ScopeType.HTTP}

    async def handle(
        self, scope: Scope, receive: Receive, send: Send, next_app: ASGIApp
    ) -> None:
        locale = resolve_locale(Request(scope))
        _current_locale.set(locale)
        _current.set(get_translator(locale))
        await next_app(scope, receive, send)
