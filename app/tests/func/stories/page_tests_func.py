import re
from collections.abc import Callable

import httpx
import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from selenium.common.exceptions import (
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from splinter.driver import DriverAPI

# ВАЖНО: именно ``app.tests.conftest``, а не ``tests.conftest``. pytest грузит
# conftest как ``app.tests.conftest`` (т.к. у ``app`` есть ``__init__.py``), и
# только у этого инстанса модуля хуки ``pytest_bdd_before_step`` заполняют
# состояние текущего шага. Импорт ``tests.conftest`` создавал ВТОРОЙ инстанс
# модуля, из-за чего ``_bdd_step_prefix()`` всегда возвращал пустую строку.
from app.tests.conftest import _bdd_step_prefix, _gettext_for

scenarios("../")


def cleaner(expected_text: str) -> str:
    """очищает текст от кавычек"""
    return expected_text.replace('"', "").replace("'", "")


# ============================================================
#                  ПОЛЬЗОВАТЕЛИ И ИХ СЕССИИ
# ============================================================


class _UserSession:
    """Браузер и ожидание конкретного пользователя."""

    def __init__(self, browser: DriverAPI, waiter: WebDriverWait) -> None:
        self.browser = browser
        self.waiter = waiter
        # URL перед последним действием, которое могло сменить страницу
        # (клик/отправка формы). Нужно для шага «адрес страницы не изменился».
        self.before_url: str | None = None


class Users:
    """Реестр пользователей.

    Каждому именованному пользователю соответствует собственный браузер,
    поэтому сценарии с несколькими пользователями работают в независимых
    сессиях (с разными cookie и адресами). Пока пользователь не назван,
    используется общий браузер фикстуры ``browser``.
    """

    def __init__(
        self,
        *,
        default_browser: DriverAPI,
        default_waiter: WebDriverWait,
        make_browser: Callable[[str], DriverAPI],
        wait_seconds: float,
    ) -> None:
        self._make_browser = make_browser
        self._wait_seconds = wait_seconds
        self._sessions: dict[str, _UserSession] = {}
        self._default = _UserSession(default_browser, default_waiter)
        self.current: _UserSession = self._default

    def login(self, name: str) -> _UserSession:
        """Возвращает сессию пользователя name, создавая её при первом обращении."""
        session = self._sessions.get(name)
        if session is None:
            browser = self._make_browser(name)
            session = _UserSession(
                browser,
                WebDriverWait(
                    browser.driver,
                    timeout=self._wait_seconds,
                    poll_frequency=0.1,
                ),
            )
            self._sessions[name] = session
        self.current = session
        return session

    def get(self, name: str) -> _UserSession:
        """Возвращает сессию пользователя и делает её текущей."""
        return self.login(name)

    def __getitem__(self, name: str) -> _UserSession:
        """Возвращает уже созданную сессию пользователя."""
        try:
            return self._sessions[name]
        except KeyError:
            raise AssertionError(
                f"{_bdd_step_prefix()}Пользователь {name!r} ещё не заходил ни на одну страницу"
            ) from None

    def reset_current(self) -> None:
        """Переключает контекст обратно на общий браузер."""
        self.current = self._default

    @property
    def default(self) -> _UserSession:
        """Сессия общего браузера (для шагов без явного пользователя)."""
        return self._default


@pytest.fixture(scope="session")
def _user_browser_parents() -> dict[str, Callable[[], None]]:
    """Стабильные объекты-«родители» для пула браузеров pytest-splinter.

    pytest-splinter кэширует браузеры в ``browser_pool`` по ``id(parent)``.
    Отдельный объект на каждого пользователя даёт отдельный браузер,
    который при этом переиспользуется между тестами сессии.
    """
    return {}


def _user_parent(name: str) -> Callable[[], None]:
    """Создаёт уникальный «родитель» с понятным именем для скриншотов."""

    def parent() -> None:
        """Псевдо-фикстура пользователя (используется только как ключ пула)."""

    parent.__name__ = f"browser_{name}"
    return parent


# id() браузеров, которым мы переопределяли Accept-Language. Нужен, чтобы
# сбрасывать заголовок только у тех браузеров, где он реально менялся (иначе
# на каждый тест зря дёргали бы CDP у всех браузеров сессии).
_accept_language_overridden: set[int] = set()


def _set_accept_language(browser: DriverAPI, lang: str) -> None:
    """Задаёт Accept-Language браузера через CDP (Chrome).

    Кука ``locale`` имеет приоритет над заголовком (см. ``app/i18n.py``),
    поэтому локаль через Accept-Language работает, только когда кука не
    выставлена — а перед каждым тестом мы её чистим.
    """
    driver = browser.driver
    driver.execute_cdp_cmd("Network.enable", {})
    driver.execute_cdp_cmd(
        "Network.setExtraHTTPHeaders",
        {"headers": {"Accept-Language": lang}},
    )
    _accept_language_overridden.add(id(browser))


def _reset_accept_language(browser: DriverAPI) -> None:
    """Снимает переопределение Accept-Language (возврат к значению из prefs)."""
    driver = browser.driver
    driver.execute_cdp_cmd("Network.enable", {})
    driver.execute_cdp_cmd("Network.setExtraHTTPHeaders", {"headers": {}})
    _accept_language_overridden.discard(id(browser))


def _clear_browser_state(browser: DriverAPI) -> None:
    """Чистит куки браузера; Accept-Language сбрасывает только если менялся.

    Вызывается лениво — при первом использовании браузера в тесте (см. фикстуру
    ``users``), а не у всех браузеров подряд. Так стоимость на тест
    пропорциональна числу реально задействованных браузеров, а не их общему
    количеству в сессии.

    Куки чистим через CDP ``Network.clearBrowserCookies``: к моменту вызова
    pytest-splinter уже увёл браузер на ``about:blank`` (см.
    ``prepare_browser``), а WebDriver-овский ``cookies.delete_all()`` на
    ``about:blank`` не удаляет куки домена приложения (или бросает
    исключение). Из-за этого, например, кука ``locale`` протекала между
    тестами и страница рендерилась не на том языке.
    """
    driver = browser.driver
    try:
        driver.execute_cdp_cmd("Network.enable", {})
        driver.execute_cdp_cmd("Network.clearBrowserCookies", {})
    except WebDriverException:
        # Не Chrome / CDP недоступен — падаем на обычный (best-effort) способ.
        try:
            browser.cookies.delete_all()
        except WebDriverException:
            pass
    if id(browser) in _accept_language_overridden:
        try:
            _reset_accept_language(browser)
        except WebDriverException:
            pass


@pytest.fixture(scope="function")
def users(
    request,
    browser: DriverAPI,
    waiter: WebDriverWait,
    browser_instance_getter,
    _user_browser_parents: dict[str, Callable[[], None]],
    wait_seconds: float,
) -> Users:
    """Реестр пользователей для сценариев с несколькими браузерами."""

    # Общий браузер переиспользуется между тестами — чистим его состояние
    # в начале теста (pytest-splinter свою очистку делает no-op, см. выше).
    _clear_browser_state(browser)

    def make_browser(name: str) -> DriverAPI:
        parent = _user_browser_parents.setdefault(name, _user_parent(name))
        user_browser = browser_instance_getter(request, parent)
        # Браузер пользователя тоже переиспользуется — чистим при первом
        # обращении в этом тесте (а не у всех браузеров сессии сразу).
        _clear_browser_state(user_browser)
        return user_browser

    return Users(
        default_browser=browser,
        default_waiter=waiter,
        make_browser=make_browser,
        wait_seconds=wait_seconds,
    )


# ============================================================
#                        ШАГИ: GIVEN
# ============================================================


@then(parsers.parse("доступен favicon"))
def check_favicon_url(browser: DriverAPI):
    driver = browser.driver

    # Ищем тег <link rel="icon"> или <link rel="shortcut icon">
    links = driver.find_elements(By.CSS_SELECTOR, "link[rel*='icon']")
    if not links:
        # Если тега нет, браузер запрашивает /favicon.ico по умолчанию
        favicon_url = driver.current_url.rstrip("/") + "/favicon.ico"
    else:
        favicon_url = links[0].get_attribute("href")

    # Проверяем доступность
    resp = httpx.get(favicon_url, follow_redirects=True, timeout=5)
    if resp.status_code >= 400:
        raise AssertionError(
            f"{_bdd_step_prefix()}Favicon недоступен: {favicon_url} вернул {resp.status_code}"
        )


def _parse_params_list(raw: str) -> dict[str, str]:
    """Разбирает 'f=foo, b=bar, z=buzz' → {'f': 'foo', 'b': 'bar', 'z': 'buzz'}.

    Допускает пробелы вокруг запятых и '='. Значения могут быть в кавычках.
    """
    params: dict[str, str] = {}
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise AssertionError(
                f"{_bdd_step_prefix()}Параметр {part!r} должен иметь вид key=value"
            )
        k, v = part.split("=", 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and v[0] in "\"'" and v[-1] == v[0]:
            v = v[1:-1]
        params[k] = v
    return params


def _build_url(
    url_for: Callable[..., str],
    page_name: str,
    params: dict[str, str],
) -> str:
    """Собирает URL из имени страницы/плейсхолдера и словаря параметров.

    - Если page_name развернулся в полный URL — параметры добавляются вручную
      (с учётом уже имеющегося '?').
    - Иначе — url_for(page_name, **params).
    """
    resolved_name = _resolve_placeholders(page_name, {"url_for": url_for})
    resolved_params = {
        k: _resolve_placeholders(v, {"url_for": url_for}) for k, v in params.items()
    }

    if resolved_name.startswith(("http://", "https://", "/")):
        if not resolved_params:
            return resolved_name
        sep = "&" if "?" in resolved_name else "?"
        query = "&".join(f"{k}={v}" for k, v in resolved_params.items())
        return f"{resolved_name}{sep}{query}"

    return url_for(resolved_name, **resolved_params)


def _visit_page(
    session: _UserSession, url_for: Callable[..., str], page_name: str
) -> None:
    """Открывает страницу в сессии: имя/плейсхолдер или готовый URL."""
    resolved = _resolve_placeholders(page_name, {"url_for": url_for})
    if resolved.startswith(("http://", "https://", "/")):
        session.browser.visit(resolved)
    else:
        session.browser.visit(url_for(resolved))


@given(parsers.parse("я захожу на страницу {page_name}"))
def get_page(users: Users, url_for: Callable[[str], str], page_name: str):
    """Заходит на страницу.

    page_name может быть:
      - именем страницы: 'index' → url_for('index')
      - плейсхолдером: '{{index}}' → url_for('index')
      - готовым URL: 'http://...' или '/path' → visit напрямую
    """
    resolved = _resolve_placeholders(page_name, {"url_for": url_for})
    users.reset_current()
    if resolved.startswith(("http://", "https://", "/")):
        users.current.browser.visit(resolved)
    else:
        users.current.browser.visit(url_for(resolved))


@given(
    parsers.parse(
        "я захожу на страницу {page_name} с параметром {param_name}={param_value}"
    ),
)
def get_page_w_parameter(
    users: Users,
    url_for: Callable[[str], str],
    page_name: str,
    param_name: str,
    param_value: str,
):
    """Заходит на страницу с одним параметром (через единый _build_url)."""
    url = _build_url(url_for, page_name, {param_name: param_value})
    users.reset_current()
    users.current.browser.visit(url)


@given(
    parsers.parse("я захожу на страницу {page_name} с параметрами {params}"),
)
def get_page_w_params(
    users: Users,
    url_for: Callable[[str], str],
    page_name: str,
    params: str,
):
    """Заходит на страницу с несколькими параметрами.

    Пример: 'с параметрами f=foo, b=bar, z=buzz'.
    """
    url = _build_url(url_for, page_name, _parse_params_list(params))
    users.reset_current()
    users.current.browser.visit(url)


@given(parsers.parse("пользователь {user} заходит на страницу {page_name}"))
@given(parsers.parse("{user} заходит на страницу {page_name}"))
@when(parsers.parse("пользователь {user} заходит на страницу {page_name}"))
@when(parsers.parse("{user} заходит на страницу {page_name}"))
def user_visits_page(
    users: Users, url_for: Callable[[str], str], user: str, page_name: str
):
    """Пользователь user открывает страницу page_name в собственной сессии."""
    resolved = _resolve_placeholders(page_name, {"url_for": url_for})
    if resolved.startswith(("http://", "https://", "/")):
        users.login(user).browser.visit(resolved)
    else:
        users.login(user).browser.visit(url_for(resolved))


@given(
    parsers.parse(
        "пользователь {user} заходит на страницу {page_name} "
        "с параметром {param_name}={param_value}"
    ),
)
@given(
    parsers.parse(
        "{user} заходит на страницу {page_name} "
        "с параметром {param_name}={param_value}"
    ),
)
@when(
    parsers.parse(
        "пользователь {user} заходит на страницу {page_name} "
        "с параметром {param_name}={param_value}"
    ),
)
@when(
    parsers.parse(
        "{user} заходит на страницу {page_name} "
        "с параметром {param_name}={param_value}"
    ),
)
def user_visits_page_w_parameter(
    users: Users,
    url_for: Callable[[str], str],
    user: str,
    page_name: str,
    param_name: str,
    param_value: str,
):
    """Пользователь user открывает страницу с одним параметром (через _build_url)."""
    url = _build_url(url_for, page_name, {param_name: param_value})
    users.login(user).browser.visit(url)


@given(
    parsers.parse(
        "пользователь {user} заходит на страницу {page_name} " "с параметрами {params}"
    ),
)
def user_visits_page_w_params(
    users: Users,
    url_for: Callable[[str], str],
    user: str,
    page_name: str,
    params: str,
):
    """Пользователь user открывает страницу с несколькими параметрами.

    page_name и значения параметров могут содержать плейсхолдеры {{...}}.
    Пример: 'с параметрами f=foo, b=bar, z=buzz'.
    """
    url = _build_url(url_for, page_name, _parse_params_list(params))
    users.login(user).browser.visit(url)


# --- заход на страницу с локалью (Accept-Language) -------------------------
# Определяем ПОСЛЕ общих шагов «... заходит на страницу ...»: их parse-паттерны
# жадно поглощают «с локалью ...» в page_name, а pytest-bdd при неоднозначности
# берёт последний зарегистрированный шаг. Поэтому более специфичные шаги
# обязаны идти ниже.


@given(parsers.parse("я захожу на страницу {page_name} с локалью {lang}"))
@when(parsers.parse("я захожу на страницу {page_name} с локалью {lang}"))
def get_page_with_locale(
    users: Users, url_for: Callable[[str], str], page_name: str, lang: str
):
    """Заходит на страницу, выставив браузеру Accept-Language = lang.

    Пример: «Допустим я захожу на страницу {{index}} с локалью en».
    """
    users.reset_current()
    _set_accept_language(users.current.browser, lang)
    _visit_page(users.current, url_for, page_name)


@given(
    parsers.parse(
        "пользователь {user} заходит на страницу {page_name} с локалью {lang}"
    ),
)
@given(parsers.parse("{user} заходит на страницу {page_name} с локалью {lang}"))
@when(
    parsers.parse(
        "пользователь {user} заходит на страницу {page_name} с локалью {lang}"
    ),
)
@when(parsers.parse("{user} заходит на страницу {page_name} с локалью {lang}"))
def user_visits_page_with_locale(
    users: Users,
    url_for: Callable[[str], str],
    user: str,
    page_name: str,
    lang: str,
):
    """Пользователь user заходит на страницу с Accept-Language = lang.

    Пример: «Допустим Alice заходит на страницу {{index}} с локалью en».
    """
    session = users.login(user)
    _set_accept_language(session.browser, lang)
    _visit_page(session, url_for, page_name)


# ============================================================
#                        ШАГИ: WHEN
# ============================================================


def _click(waiter: WebDriverWait, elem_id: str, session: _UserSession) -> None:
    """Кликает по элементу с id=elem_id и ждёт завершения навигации/обновления."""
    session.before_url = session.browser.url
    element = waiter.until(EC.element_to_be_clickable((By.ID, elem_id)))
    element.click()
    # делаем timeout чтобы изменения успели примениться
    # TODO: улучшить для HTMX
    _wait_until_detached(waiter, element)
    _wait_ready(waiter)


@when(parsers.parse("я кликаю на элемент с id={elem_id}"))
@given(parsers.parse("я кликаю на элемент с id={elem_id}"))
def click_element_by_id(users: Users, elem_id: str):
    session = users.default
    _click(session.waiter, elem_id, session)


@when(parsers.parse("{user} кликает на элемент с id={elem_id}"))
@given(parsers.parse("{user} кликает на элемент с id={elem_id}"))
def user_clicks_element_by_id(users: Users, user: str, elem_id: str):
    session = users.get(user)
    _click(session.waiter, elem_id, session)


@when(parsers.parse("я ввожу в элемент с id={elem_id} текст {input_text}"))
@given(parsers.parse("я ввожу в элемент с id={elem_id} текст {input_text}"))
def enter_text_into_id(
    users: Users, elem_id: str, input_text: str
):
    session = users.default
    _enter_text(session.waiter, elem_id, input_text, session)


@when(parsers.parse("я ввожу в элемент с id={elem_id} текст {input_text} без кавычек"))
@given(parsers.parse("я ввожу в элемент с id={elem_id} текст {input_text} без кавычек"))
def enter_quotted_text_into_id(
    users: Users, elem_id: str, input_text: str
):
    session = users.default
    _enter_text(session.waiter, elem_id, cleaner(input_text), session)


@when(
    parsers.parse(
        "{user} вводит в элемент с id={elem_id} текст {input_text} без кавычек"
    )
)
@given(
    parsers.parse(
        "{user} вводит в элемент с id={elem_id} текст {input_text} без кавычек"
    )
)
def user_enters_quotted_text(users: Users, user: str, elem_id: str, input_text: str):
    """Пользователь user вводит текст в поле своей сессии и отправляет форму."""
    session = users.get(user)
    _enter_text(session.waiter, elem_id, cleaner(input_text), session)


def _set_window_size(browser, hor: int, vert: int) -> None:
    """Устанавливает размер окна для splinter-браузера."""
    driver = browser.driver
    hor = int(hor)
    vert = int(vert)

    # Selenium 4: set_window_rect({width, height})
    if hasattr(driver, "set_window_rect"):
        driver.set_window_rect(width=hor, height=vert)
        return

    # Selenium 3: set_window_size
    if hasattr(driver, "set_window_size"):
        driver.set_window_size(hor, vert)
        return

    # Fallback через CDP / JS
    driver.execute_script(f"window.resizeTo({hor}, {vert});")


@when(parsers.parse("я устанавливаю размер экрана {hor}x{vert}"))
@given(parsers.parse("я устанавливаю размер экрана {hor}x{vert}"))
@when(parsers.parse("я устанавливаю размер экрана {hor}×{vert}"))
@given(parsers.parse("я устанавливаю размер экрана {hor}×{vert}"))
def set_browser_size(users: Users, hor: int, vert: int):
    _set_window_size(users.current.browser, hor, vert)


@when(parsers.parse("{user} устанавливает размер экрана {hor}x{vert}"))
@given(parsers.parse("{user} устанавливает размер экрана {hor}x{vert}"))
@when(parsers.parse("{user} устанавливает размер экрана {hor}×{vert}"))
@given(parsers.parse("{user} устанавливает размер экрана {hor}×{vert}"))
def user_set_browser_size(users: Users, user: str, hor: int, vert: int):
    session = users.get(user)
    _set_window_size(session.browser, hor, vert)


def _enter_text(
    waiter: WebDriverWait, elem_id: str, text: str, session: _UserSession
) -> None:
    """Вводит текст в поле и отправляет форму, дожидаясь смены страницы.

    ``element.submit()`` запускает навигацию асинхронно. Если сразу после него
    искать элемент заново (как делает следующий шаг), WebDriver может вернуть
    элемент ещё не заменённой страницы — он тут же станет «устаревшим», и
    следующий ``send_keys`` упадёт с StaleElementReferenceException. Поэтому
    явно ждём, пока элемент прежней страницы отсоединится от DOM.
    """
    session.before_url = session.browser.url
    element = waiter.until(EC.presence_of_element_located((By.ID, elem_id)))
    element.send_keys(text)
    element.submit()
    _wait_until_detached(waiter, element)
    _wait_ready(waiter)


def _wait_until_detached(waiter: WebDriverWait, element) -> None:
    """Ждёт, пока элемент отсоединится от DOM, переживая гонку при навигации.

    Штатный ``EC.staleness_of`` ловит только StaleElementReferenceException, а
    Chrome во время перехода на новую страницу иногда отвечает на
    ``is_enabled()`` ошибкой инспектора "Node with given id does not belong to
    the document" (WebDriverException, code -32000). Такое состояние тоже
    считаем «элемент отвалился».
    """

    def _detached(_driver) -> bool:
        try:
            element.is_enabled()
        except StaleElementReferenceException:
            return True
        except WebDriverException as exc:
            return "does not belong to the document" in str(exc)
        return False

    waiter.until(_detached)


def _wait_ready(waiter: WebDriverWait) -> None:
    """Ждёт полной загрузки текущего документа (``document.readyState``).

    Нужно после кликов/отправок формы, которые ведут на редирект (например,
    переключение языка: ``/lang/{lang}`` → 302): без этого ``browser.url``
    может вернуть промежуточный адрес ``/lang/...``, и проверка «адрес не
    изменился» станет мигающей. Для HTMX-обновлений (без навигации) readyState
    остаётся ``complete`` — ждать нечего.

    Best-effort: если страница не успела догрузиться за таймаут, не падаем —
    проверки адреса/контента всё равно дадут понятную ошибку.
    """
    try:
        waiter.until(
            lambda driver: driver.execute_script("return document.readyState")
            == "complete"
        )
    except WebDriverException:
        # TimeoutException — подкласс WebDriverException; во время навигации
        # execute_script может кинуть «no such execution context».
        pass


# ============================================================
#                        ШАГИ: THEN (АДРЕС)
# ============================================================


def _clean_regex(pattern: str) -> str:
    """Убирает кавычки и префикс ``r`` из регулярного выражения шага."""
    return cleaner(pattern).removeprefix("r")


# ============================================================
#              ПОДСТАНОВКА {{name(...)}} → url_for(...)
# ============================================================

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")


def _parse_placeholder_call(body: str):
    """Разбирает 'index(q=hello,w=word)' → ('index', {}, {'q': 'hello', 'w': 'word'})
    и 'static(site.css)' → ('static', ('site.css',), {}).

    Возвращает (name, args, kwargs).
    Допускает пробелы вокруг запятых и '='. Значения — без кавычек
    (кавычки, если есть, снимаются).
    """
    body = body.strip()
    m = re.match(r"^([\w-]+)\s*(?:\((.*)\))?$", body)
    if not m:
        raise AssertionError(
            f"{_bdd_step_prefix()}Не удалось разобрать плейсхолдер {{{{{body}}}}}"
        )
    name = m.group(1)
    args_raw = m.group(2)
    args: list[str] = []
    kwargs: dict[str, str] = {}
    if args_raw and args_raw.strip():
        parts = [p.strip() for p in args_raw.split(",") if p.strip()]
        # Если есть '=' хотя бы в одной части — режим kwargs.
        if any("=" in p for p in parts):
            for part in parts:
                if "=" not in part:
                    raise AssertionError(
                        f"{_bdd_step_prefix()}Аргумент {part!r} в {{{{{body}}}}} должен иметь вид key=value"
                    )
                k, v = part.split("=", 1)
                k = k.strip()
                v = v.strip()
                if len(v) >= 2 and v[0] in "\"'" and v[-1] == v[0]:
                    v = v[1:-1]
                kwargs[k] = v
        else:
            # Позиционные аргументы: 'static(site.css)' или 'static(site.css, js)'
            for part in parts:
                v = part.strip()
                if len(v) >= 2 and v[0] in "\"'" and v[-1] == v[0]:
                    v = v[1:-1]
                args.append(v)
    return name, args, kwargs


def _resolve_placeholders(text: str, callables: dict[str, Callable[..., str]]) -> str:
    """Заменяет все {{name}} / {{name(...)}} на вызов соответствующей функции.

    - 'index' / 'index(q=hello)' → url_for('index', q='hello')
    - 'static' / 'static(site.css)' → static('site.css')
    - 'gettext_ru(Создать новый список To-Do)' → перевод на ru
    - 'gettext_en(...)' → перевод на en
    """

    builtins = {
        "gettext_ru": _gettext_for("ru"),
        "gettext_en": _gettext_for("en"),
    }

    for key, value in builtins.items():
        callables.setdefault(key, value)

    def _sub(m: re.Match) -> str:
        name, args, kwargs = _parse_placeholder_call(m.group(1))
        if name in callables:
            return callables[name](*args, **kwargs)
        return callables["url_for"](name, *args, **kwargs)

    return _PLACEHOLDER_RE.sub(_sub, text)


# ============================================================
#                  ПОЛОЖЕНИЕ ЭЛЕМЕНТА
# ============================================================

_COORD = r"(?:центр|-?\d+)"

_POS_X_RE = re.compile(rf"по-x\s+({_COORD})(?:\s*±\s*(\d+))?")
_POS_Y_RE = re.compile(rf"по-y\s+({_COORD})(?:\s*±\s*(\d+))?")
_POS_PAIR_RE = re.compile(rf"\(\s*({_COORD})\s*,\s*({_COORD})\s*\)(?:\s*±\s*(\d+))?")


DEFAULT_TOLERANCE = 0


def _parse_coord(raw: str):
    """'центр' → 'центр', иначе int."""
    return "центр" if raw == "центр" else int(raw)


def _parse_position_spec(rest: str):
    """Разбирает 'хвост' правила в (x, dx, y, dy).

    x/y — int | 'центр' | None. Дельта по умолчанию DEFAULT_TOLERANCE.
    """
    rest = rest.strip()

    m = _POS_PAIR_RE.search(rest)
    if m:
        x = _parse_coord(m.group(1))
        y = _parse_coord(m.group(2))
        d = int(m.group(3)) if m.group(3) is not None else DEFAULT_TOLERANCE
        return x, d, y, d

    x = dx = y = dy = None
    mx = _POS_X_RE.search(rest)
    if mx:
        x = _parse_coord(mx.group(1))
        dx = int(mx.group(2)) if mx.group(2) is not None else DEFAULT_TOLERANCE
    my = _POS_Y_RE.search(rest)
    if my:
        y = _parse_coord(my.group(1))
        dy = int(my.group(2)) if my.group(2) is not None else DEFAULT_TOLERANCE

    if x is None and y is None:
        raise AssertionError(
            f"{_bdd_step_prefix()}Не удалось разобрать ожидаемое положение из {rest!r}. "
            f"Ожидается 'по-x N±d', 'по-y N±d', '(N, M)±d' "
            f"или 'центр' вместо N/M."
        )
    return x, dx, y, dy


def _resolve_axis(value, tolerance, *, elem_pos, doc_size, viewport_center):
    """Возвращает (expected_abs, diff, описание) для одной оси.

    value:
      - 'центр'  → центр элемента vs центр вьюпорта;
      - >= 0     → от левого/верхнего края документа;
      - < 0      → от правого/нижнего края документа (doc_size + value).
    """
    if value == "центр":
        diff = elem_pos - viewport_center
        return viewport_center, diff, f"центр вьюпорта {viewport_center}±{tolerance}"

    if value >= 0:
        return value, elem_pos - value, f"{value}±{tolerance}"

    expected = doc_size + value  # напр. doc=1000, value=-20 → 980
    return (
        expected,
        elem_pos - expected,
        (f"{value} (от правого/нижнего края, т.е. {expected})±{tolerance}"),
    )


@then(parsers.parse("расположение элемента с id={elem_id} {rest}"))
def check_element_position(
    browser: DriverAPI,
    waiter: WebDriverWait,
    elem_id: str,
    rest: str,
):
    """Проверяет положение элемента с id=elem_id.

    Формы:
        по-x 512±10
        по-x 512±10 по-y 100±10
        по-y 100±10
        по-x центр±10 по-y центр±10
        (512, 100)±10
        (центр, центр)±10
        (512, 100)±10            # пара без префикса
        по-x (512, 100)±10       # пара с префиксом

    Отрицательные значения:
        x < 0  — от правого края документа;
        y < 0  — от нижнего края документа.
        Напр. по-x -20±10 означает «20 px от правого края»,
        по-y -10±5 — «10 px от нижнего края».

    Число (неотрицательное) — левый верхний угол элемента (element.rect)
    в координатах документа.
    'центр' — центр элемента должен совпадать с центром вьюпорта
    (window.innerWidth/2, window.innerHeight/2). ±d необязательна.
    """
    x, dx, y, dy = _parse_position_spec(rest)

    element = waiter.until(EC.presence_of_element_located((By.ID, elem_id)))
    rect = element.rect  # x, y, width, height (в координатах документа)

    elem_cx = rect["x"] + rect["width"] / 2
    elem_cy = rect["y"] + rect["height"] / 2

    vp_w, vp_h = browser.driver.execute_script(
        "return [window.innerWidth, window.innerHeight];"
    )
    vp_cx, vp_cy = vp_w / 2, vp_h / 2

    doc_w, doc_h = browser.driver.execute_script(
        "return [document.documentElement.scrollWidth, "
        "document.documentElement.scrollHeight];"
    )

    errors = []

    if x is not None:
        elem_pos = elem_cx if x == "центр" else rect["x"]
        _exp, diff, desc = _resolve_axis(
            x,
            dx,
            elem_pos=elem_pos,
            doc_size=doc_w,
            viewport_center=vp_cx,
        )
        if abs(diff) > dx:
            errors.append(
                f"по-x: ожидалось {desc}, получено {elem_pos} "
                f"(отклонение {diff:+.1f})"
            )

    if y is not None:
        elem_pos = elem_cy if y == "центр" else rect["y"]
        _exp, diff, desc = _resolve_axis(
            y,
            dy,
            elem_pos=elem_pos,
            doc_size=doc_h,
            viewport_center=vp_cy,
        )
        if abs(diff) > dy:
            errors.append(
                f"по-y: ожидалось {desc}, получено {elem_pos} "
                f"(отклонение {diff:+.1f})"
            )

    if errors:
        raise AssertionError(
            f"{_bdd_step_prefix()}Элемент id={elem_id!r} расположен не в ожидаемом месте: "
            + "; ".join(errors)
            + f". rect={rect}, viewport={vp_w}x{vp_h}, doc={doc_w}x{doc_h}"
        )


@then(parsers.parse("адрес страницы соответствует {pattern}"))
def check_url_matches(users: Users, pattern: str):
    """Проверяет, что адрес текущей страницы соответствует регулярному выражению."""
    regex = _clean_regex(pattern)
    url = users.current.browser.url
    if re.search(regex, url) is None:
        raise AssertionError(
            f"{_bdd_step_prefix()}Адрес {url!r} не соответствует регулярному выражению {regex!r}"
        )


@then(parsers.parse("адрес страницы {user_a} не равен адресу страницы {user_b}"))
def check_urls_differ(users: Users, user_a: str, user_b: str):
    """Проверяет, что у двух пользователей разные адреса."""
    url_a = users[user_a].browser.url
    url_b = users[user_b].browser.url
    if url_a == url_b:
        raise AssertionError(
            f"{_bdd_step_prefix()}Ожидались разные адреса, но у {user_a} и {user_b} — {url_a!r}"
        )


def _assert_url_unchanged(session: _UserSession, who: str) -> None:
    """Проверяет, что адрес сессии не изменился после последнего действия."""
    if session.before_url is None:
        raise AssertionError(
            f"{_bdd_step_prefix()}Нечего сравнивать: перед этим не было действия, "
            "которое могло сменить адрес (клик/отправка формы)"
        )
    now = session.browser.url
    if now != session.before_url:
        raise AssertionError(
            f"{_bdd_step_prefix()}Адрес страницы изменился{who}: "
            f"было {session.before_url!r}, стало {now!r}"
        )


@then(parsers.parse("адрес страницы не изменился"))
def check_url_unchanged(users: Users):
    """Адрес текущей страницы не изменился после последнего действия."""
    _assert_url_unchanged(users.default, "")


@then(parsers.parse("адрес страницы {user} не изменился"))
def check_user_url_unchanged(users: Users, user: str):
    """Адрес страницы пользователя не изменился после последнего действия."""
    _assert_url_unchanged(users[user], f" у {user}")


# ============================================================
#                      ВСПОМОГАТЕЛЬНОЕ
# ============================================================


def _find_by_locators(
    waiter: WebDriverWait,
    locators: list[tuple[str, str]],
    *,
    require: bool = True,
):
    """Ищет элементы по цепочке локаторов в ОДНОЙ сессии.

    locators — список (by, value) от внешнего контейнера к внутреннему.
    Если locators пуст — возвращает None (вся страница).
    require=False — не ждёт появления (для отрицательных проверок).
    """
    if not locators:
        return None
    parents = None
    for i, (by, value) in enumerate(locators):
        parents = _find_all_in(waiter, parents, by, value, require=require)
        if not parents:
            # Для require=True _find_all_in уже бросит TimeoutException,
            # сюда попадём только при require=False.
            return []
    return parents


def _find_quoted(text: str):
    """Содержимое первой quoted-строки (одинарной или двойной) или None."""
    m = re.search(r"""(['"])(.*?)\1""", text)
    return m.group(2) if m else None


def _extract_text(rest: str) -> str:
    """
    Достаёт искомый текст из 'хвоста' правила.

    Логика:
      - если есть маркер 'без кавычек' (до или после текста) — берём
        содержимое первой quoted-строки без кавычек;
      - если маркера нет — весь остаток строки и есть искомый текст.
    """
    rest = rest.strip()

    has_marker = re.search(r"\bбез\s+кавычек\b", rest) is not None
    if has_marker:
        cleaned = re.sub(r"\bбез\s+кавычек\b", "", rest).strip()
        quoted = _find_quoted(cleaned)
        return quoted if quoted is not None else cleaned

    return rest.strip()


# ============================================================
#                       ЛОКАТОРЫ
# ============================================================

_LOCATOR_PATTERNS = [
    # 'в элементе с id=foo'  /  'в элементе с id="foo"'  /  "id='foo'"
    (
        re.compile(r"""^в\s+элементе\s+с\s+id\s*=\s*(['"]?)([^'"]+?)\1\s*$"""),
        lambda m: (By.ID, m.group(2)),
    ),
    # 'в тэге tr'  /  'в тэге "tr"'
    (
        re.compile(r"""^в\s+тэге\s+(['"]?)([^'"]+?)\1\s*$"""),
        lambda m: (By.TAG_NAME, m.group(2)),
    ),
    # 'в элементе с классом foo'
    (
        re.compile(r"""^в\s+элементе\s+с\s+классом\s+(['"]?)([^'"]+?)\1\s*$"""),
        lambda m: (By.CLASS_NAME, m.group(2)),
    ),
    # 'в элементе с css селектором ...'
    (
        re.compile(
            r"""^в\s+элементе\s+с\s+css\s+селектором\s+(['"]?)([^'"]+?)\1\s*$"""
        ),
        lambda m: (By.CSS_SELECTOR, m.group(2)),
    ),
]


def _parse_locator(rule: str):
    """Если правило — локатор, возвращает (by, value), иначе None."""
    for pattern, builder in _LOCATOR_PATTERNS:
        m = pattern.match(rule)
        if m:
            return builder(m)
    return None


# ============================================================
#        ЛОКАТОР ПО АТРИБУТУ: 'в meta-элементе rel=canonical'
# ============================================================

# 'в meta-элементе rel=canonical' / 'в link-элементе rel=stylesheet'
# / 'в meta-элементе property=og:url'
_ATTR_LOCATOR_RE = re.compile(
    r"""^в\s+([\w-]+)-элементе\s+([\w:-]+)\s*=\s*(['"]?)([^'"]+?)\3\s*$"""
)


def _parse_attr_locator(rule: str):
    """Если правило — 'в <tag>-элементе <attr>=<value>', вернуть (by, value).

    Ищем по XPath: //tag[@attr='value']. Возвращает (By.XPATH, expr).
    """
    m = _ATTR_LOCATOR_RE.match(rule)
    if not m:
        return None
    tag, attr, _q, val = m.group(1), m.group(2), m.group(3), m.group(4)
    # Экранируем одинарные кавычки в значении для XPath
    safe_val = val.replace("'", "\\'")
    return (By.XPATH, f"//{tag}[@{attr}='{safe_val}']")


# ============================================================
#        ПРОВЕРКА АТРИБУТА: 'есть href=http://...'
# ============================================================

_ATTR_VALUE_RE = re.compile(r"""^(?:я\s+)?есть\s+([\w:-]+)\s*=\s*(['"]?)(.+?)\2\s*$""")


def _parse_attr_value(rule: str):
    """Если правило — 'есть attr=value', вернуть (attr, value), иначе None."""
    m = _ATTR_VALUE_RE.match(rule)
    if not m:
        return None
    return m.group(1), m.group(3)


def _raw_attribute(el, attr_name: str) -> str | None:
    """Возвращает сырое (как в HTML) значение атрибута из outerHTML.

    Selenium get_attribute('href') / ('src') / ('action') возвращает
    разрешённый абсолютный URL (браузер резолвит его относительно
    document.baseURI). outerHTML хранит атрибут в том виде, как он записан
    в разметке. Для проверок «как в итоговом HTML» используем именно его.
    """
    try:
        html = el.get_attribute("outerHTML") or ""
    except WebDriverException:
        return None

    # Ищем attr_name="..." или attr_name='...' или attr_name=value (без кавычек)
    m = re.search(
        rf"""(?<![\w-]){re.escape(attr_name)}\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>"']+))""",
        html,
        re.IGNORECASE,
    )
    if not m:
        return None
    return next(g for g in m.groups() if g is not None)


def _check_attribute_equals(
    waiter: WebDriverWait,
    elements,
    attr_name: str,
    expected: str,
    *,
    locator_desc: str | None = None,
) -> None:
    """Ждёт, пока у ХОТЯ БЫ ОДНОГО элемента сырое значение атрибута attr_name
    (из HTML, без резолва браузером) будет равно expected.

    Сравнение точное (==), не подстрока.
    Если совпадения нет, в ошибке выводится:
      - описание локатора (если передано),
      - ожидаемое значение,
      - фактические сырые значения,
      - фрагменты outerHTML для наглядности.
    """
    elements = _as_list(elements)
    if elements is None:
        raise AssertionError(
            f"{_bdd_step_prefix()}Атрибут {attr_name!r} нельзя проверять без элемента-контейнера"
        )

    def _any_ok(driver) -> bool:
        for el in elements:
            val = _raw_attribute(el, attr_name)
            if val == expected:
                return True
        return False

    try:
        waiter.until(_any_ok)
    except TimeoutException:
        actual = [_raw_attribute(el, attr_name) for el in elements]
        where = locator_desc or f"элементов ({len(elements)})"
        samples = []
        for el in elements:
            try:
                html = el.get_attribute("outerHTML") or ""
            except WebDriverException:
                html = "<недоступен>"
            samples.append(html[:300])

        raise AssertionError(
            f"{_bdd_step_prefix()}Не совпало значение атрибута {attr_name!r} для {where}.\n"
            f"  Ожидалось: {expected!r}\n"
            f"  Получено:   {actual!r}\n"
            f"  Элементы:\n" + "\n".join(f"    - {s}" for s in samples)
        ) from None


# ============================================================
#                       АТРИБУТ
# ============================================================

_ATTR_PATTERN = re.compile(r"""^атрибут\s+([\w-]+)\s*$""", re.IGNORECASE)


def _parse_attribute(rule: str):
    """Если правило — 'атрибут X', вернуть имя атрибута, иначе None."""
    m = _ATTR_PATTERN.match(rule)
    return m.group(1) if m else None


# ============================================================
#                 НАЛИЧИЕ ЭЛЕМЕНТА
# ============================================================

_EXISTENCE_PATTERNS = [
    # 'есть элемент с id=foo'
    (
        re.compile(r"""^есть\s+элемент\s+с\s+id\s*=\s*(['"]?)([^'"]+?)\1\s*$"""),
        lambda m: (By.ID, m.group(2)),
    ),
    # 'есть элемент с классом foo'
    (
        re.compile(r"""^есть\s+элемент\s+с\s+классом\s+(['"]?)([^'"]+?)\1\s*$"""),
        lambda m: (By.CLASS_NAME, m.group(2)),
    ),
    # 'есть элемент с css селектором ...'
    (
        re.compile(
            r"""^есть\s+элемент\s+с\s+css\s+селектором\s+(['"]?)([^'"]+?)\1\s*$"""
        ),
        lambda m: (By.CSS_SELECTOR, m.group(2)),
    ),
    # 'есть тэг h1'
    (
        re.compile(r"""^есть\s+тэг\s+(['"]?)([^'"]+?)\1\s*$"""),
        lambda m: (By.TAG_NAME, m.group(2)),
    ),
]


def _parse_existence(rule: str):
    """Если правило — 'есть элемент/тэг ...', вернуть (by, value), иначе None."""
    for pattern, builder in _EXISTENCE_PATTERNS:
        m = pattern.match(rule)
        if m:
            return builder(m)
    return None


# ============================================================
#            ВИДИМОСТЬ ЭЛЕМЕНТА (без текста)
# ============================================================

_VISIBLE_ELEMENT_PATTERNS = [
    # 'вижу элемент с id=foo' / 'я вижу элемент с id=foo'
    (
        re.compile(
            r"""^(?:я\s+)?вижу\s+элемент\s+с\s+id\s*=\s*(['"]?)([^'"]+?)\1\s*$"""
        ),
        lambda m: (By.ID, m.group(2)),
    ),
    # 'вижу элемент с классом foo'
    (
        re.compile(
            r"""^(?:я\s+)?вижу\s+элемент\s+с\s+классом\s+(['"]?)([^'"]+?)\1\s*$"""
        ),
        lambda m: (By.CLASS_NAME, m.group(2)),
    ),
    # 'вижу элемент с css селектором ...'
    (
        re.compile(
            r"""^(?:я\s+)?вижу\s+элемент\s+с\s+css\s+селектором\s+(['"]?)([^'"]+?)\1\s*$"""
        ),
        lambda m: (By.CSS_SELECTOR, m.group(2)),
    ),
    # 'вижу тэг h1'
    (
        re.compile(r"""^(?:я\s+)?вижу\s+тэг\s+(['"]?)([^'"]+?)\1\s*$"""),
        lambda m: (By.TAG_NAME, m.group(2)),
    ),
]


def _parse_visible_element(rule: str):
    """Если правило — 'вижу элемент/тэг ...', вернуть (by, value), иначе None."""
    for pattern, builder in _VISIBLE_ELEMENT_PATTERNS:
        m = pattern.match(rule)
        if m:
            return builder(m)
    return None


def _check_element_visible(waiter: WebDriverWait, by, value) -> None:
    """Ждёт, пока хотя бы один элемент (by, value) станет видимым.

    Видимость — is_displayed(). Для <title> is_displayed() всегда False,
    поэтому для тэга title считаем видимым факт наличия (title не отображается
    в теле страницы, но он «виден» как заголовок вкладки).
    """

    def _visible(driver) -> bool:
        for el in driver.find_elements(by, value):
            try:
                if el.tag_name.lower() == "title":
                    return True
                if el.is_displayed():
                    return True
            except WebDriverException:
                continue
        return False

    try:
        waiter.until(_visible)
    except TimeoutException:
        raise AssertionError(
            f"{_bdd_step_prefix()}Ожидался видимый элемент {by}={value!r}, но он не найден "
            f"или скрыт."
        ) from None


# ============================================================
#          НЕВИДИМОСТЬ ЭЛЕМЕНТА (без текста)
# ============================================================


def _check_element_not_visible(waiter: WebDriverWait, by, value) -> None:
    """Ждёт, пока НИ ОДИН элемент (by, value) не будет видимым.

    Элемент считается «не вижу», если его нет в DOM или он есть, но
    is_displayed() == False. Для <title> is_displayed() всегда False,
    поэтому 'не вижу тэг title' выполняется, как только <title> есть в DOM
    (он и не отображается в теле страницы) — это ожидаемое поведение.
    """

    def _not_visible(driver) -> bool:
        for el in driver.find_elements(by, value):
            try:
                if el.tag_name.lower() == "title":
                    # <title> не отображается в теле — считаем «не вижу».
                    continue
                if el.is_displayed():
                    return False
            except WebDriverException:
                continue
        return True

    try:
        waiter.until(_not_visible)
    except TimeoutException:
        raise AssertionError(
            f"{_bdd_step_prefix()}Ожидалось, что элемент {by}={value!r} не виден, "
            f"но он отображается."
        ) from None


_NOT_VISIBLE_ELEMENT_PATTERNS = [
    # 'не вижу элемент с id=foo' / 'я не вижу элемент с id=foo'
    (
        re.compile(
            r"""^(?:я\s+)?не\s+вижу\s+элемент\s+с\s+id\s*=\s*(['"]?)([^'"]+?)\1\s*$"""
        ),
        lambda m: (By.ID, m.group(2)),
    ),
    # 'не вижу элемент с классом foo'
    (
        re.compile(
            r"""^(?:я\s+)?не\s+вижу\s+элемент\s+с\s+классом\s+(['"]?)([^'"]+?)\1\s*$"""
        ),
        lambda m: (By.CLASS_NAME, m.group(2)),
    ),
    # 'не вижу элемент с css селектором ...'
    (
        re.compile(
            r"""^(?:я\s+)?не\s+вижу\s+элемент\s+с\s+css\s+селектором\s+(['"]?)([^'"]+?)\1\s*$"""
        ),
        lambda m: (By.CSS_SELECTOR, m.group(2)),
    ),
    # 'не вижу тэг h1'
    (
        re.compile(r"""^(?:я\s+)?не\s+вижу\s+тэг\s+(['"]?)([^'"]+?)\1\s*$"""),
        lambda m: (By.TAG_NAME, m.group(2)),
    ),
]


def _parse_not_visible_element(rule: str):
    """Если правило — 'не вижу элемент/тэг ...', вернуть (by, value), иначе None."""
    for pattern, builder in _NOT_VISIBLE_ELEMENT_PATTERNS:
        m = pattern.match(rule)
        if m:
            return builder(m)
    return None


# ============================================================
#                 ОТСУТСТВИЕ ЭЛЕМЕНТА/ТЕКСТА
# ============================================================

# 'нет тэга table'
_NEGATIVE_TAG_PATTERN = re.compile(r"""^нет\s+тэга\s+(['"]?)([^'"]+?)\1\s*$""")

# 'нет элемента с id=foo' / '... с классом foo' / '... с css селектором ...'
_NEGATIVE_EXISTENCE_PATTERNS = [
    (
        re.compile(r"""^нет\s+элемента\s+с\s+id\s*=\s*(['"]?)([^'"]+?)\1\s*$"""),
        lambda m: (By.ID, m.group(2)),
    ),
    (
        re.compile(r"""^нет\s+элемента\s+с\s+классом\s+(['"]?)([^'"]+?)\1\s*$"""),
        lambda m: (By.CLASS_NAME, m.group(2)),
    ),
    (
        re.compile(
            r"""^нет\s+элемента\s+с\s+css\s+селектором\s+(['"]?)([^'"]+?)\1\s*$"""
        ),
        lambda m: (By.CSS_SELECTOR, m.group(2)),
    ),
]

# 'нет текста "..." без кавычек'
_NEGATIVE_TEXT_PATTERN = re.compile(r"^нет\s+текста\b(.*)$", re.IGNORECASE)

# Команда-цепочка: 'нет элемента с id=X' [; 'с тэгом Y'] ; 'с текстом Z'
# Отдельные звенья цепочки (разделены ';') разбираются ниже.
_NEGATIVE_ELEMENT_ID_PATTERN = re.compile(
    r"""^нет\s+элемента\s+с\s+id\s*=\s*(['"]?)([^'"]+?)\1\s*$"""
)
_WITH_TAG_PATTERN = re.compile(r"""^с\s+тэгом\s+(['"]?)([^'"]+?)\1\s*$""")
_WITH_TEXT_PATTERN = re.compile(r"^с\s+текстом\b(.*)$", re.IGNORECASE)
_WITH_CLASS_PATTERN = re.compile(
    r"""^с\s+class\s*=\s*(['"]?)([^'"]+?)\1\s*$""", re.IGNORECASE
)
_WITH_ID_PATTERN = re.compile(
    r"""^с\s+id\s*=\s*(['"]?)([^'"]+?)\1\s*$""", re.IGNORECASE
)
_WITH_NAME_PATTERN = re.compile(
    r"""^с\s+name\s*=\s*(['"]?)([^'"]+?)\1\s*$""", re.IGNORECASE
)


def _parse_with_class(rule: str):
    """Если правило — 'с class=X', вернуть X, иначе None."""
    m = _WITH_CLASS_PATTERN.match(rule)
    return m.group(2) if m else None


def _parse_with_id(rule: str):
    """Если правило — 'с id=X', вернуть X, иначе None."""
    m = _WITH_ID_PATTERN.match(rule)
    return m.group(2) if m else None


def _parse_with_name(rule: str):
    """Если правило — 'с name=X', вернуть X, иначе None."""
    m = _WITH_NAME_PATTERN.match(rule)
    return m.group(2) if m else None


def _parse_negative_tag(rule: str):
    """Если правило — 'нет тэга X', вернуть имя тэга, иначе None."""
    m = _NEGATIVE_TAG_PATTERN.match(rule)
    return m.group(2) if m else None


def _parse_negative_existence(rule: str):
    """Если правило — 'нет элемента ...', вернуть (by, value), иначе None."""
    for pattern, builder in _NEGATIVE_EXISTENCE_PATTERNS:
        m = pattern.match(rule)
        if m:
            return builder(m)
    return None


def _parse_negative_text(rule: str):
    """Если правило — 'нет текста ...', вернуть искомый текст, иначе None."""
    m = _NEGATIVE_TEXT_PATTERN.match(rule)
    if m is None:
        return None
    return _extract_text(m.group(1).strip())


def _parse_negative_element_id(rule: str):
    """Если правило — 'нет элемента с id=X', вернуть X, иначе None.

    Отличается от ``_parse_negative_existence`` тем, что это звено может
    продолжаться командами 'с тэгом ...' / 'с текстом ...' (см. page_checker).
    """
    m = _NEGATIVE_ELEMENT_ID_PATTERN.match(rule)
    return m.group(2) if m else None


def _parse_with_tag(rule: str):
    """Если правило — 'с тэгом X', вернуть X, иначе None."""
    m = _WITH_TAG_PATTERN.match(rule)
    return m.group(2) if m else None


def _parse_with_text(rule: str):
    """Если правило — 'с текстом ...', вернуть искомый текст, иначе None.

    Поддерживаются обе формы:
      * ``с текстом "Z" без кавычек`` — текст в кавычках, кавычки снимаются;
      * ``с текстом Z``               — текст без кавычек, берётся как есть.
    Дополнительно понимается ``с текстом "Z"`` (в кавычках, без маркера).
    """
    m = _WITH_TEXT_PATTERN.match(rule)
    if m is None:
        return None
    rest = m.group(1).strip()
    if not rest:
        return None

    # Форма с маркером 'без кавычек' — вытаскиваем содержимое кавычек.
    if re.search(r"\bбез\s+кавычек\b", rest):
        return _extract_text(rest)

    # Форма без маркера: если кавычки обрамляют ВЕСЬ текст — снимаем их,
    # иначе (в т.ч. 'с текстом Z') берём строку как есть.
    if len(rest) >= 2 and rest[0] in "\"'" and rest[-1] == rest[0]:
        return rest[1:-1]
    return rest


# ============================================================
#                   ПОИСК ЭЛЕМЕНТА
# ============================================================


def _find_all_in(waiter: WebDriverWait, parents, by, value, *, require: bool = True):
    """
    Ищет элементы (by, value) внутри parents (или на странице, если parents
    is None) и возвращает СПИСОК всех найденных.

    require=True (по умолчанию) — ждёт появления хотя бы одного элемента.
    require=False — не ждёт: сразу возвращает то, что есть сейчас; пустой
    список допустим. Нужно для отрицательных проверок ('нет текста ...'),
    где отсутствие совпадений (например, пустая таблица без строк <tr>) —
    это нормальный результат, а не ошибка.

    parents может быть:
      - None              → ищем по всей странице;
      - список элементов  → ищем внутри каждого, результаты объединяем
                            (с сохранением порядка и без дублей по id элемента);
      - пустой список     → искать негде (после шага 'нет элемента ...'),
                            сразу возвращаем пустой результат.
    """
    if parents is not None and not isinstance(parents, (list, tuple)):
        parents = [parents]

    # Пустой набор контейнеров — заведомо ничего не найдём, не ждём впустую.
    if isinstance(parents, (list, tuple)) and len(parents) == 0:
        return []

    def _collect_all(d):
        found = []
        seen = set()

        def _collect(scope):
            try:
                items = scope.find_elements(by, value)
            except WebDriverException:
                items = []
            for el in items:
                try:
                    key = el.id
                except WebDriverException:
                    key = id(el)
                if key in seen:
                    continue
                seen.add(key)
                found.append(el)

        if parents is None:
            _collect(d)
        else:
            for parent in parents:
                _collect(parent)

        return found

    if require:
        # Ждём появления хотя бы одного элемента (пустой список → опрос далее).
        return waiter.until(lambda d: _collect_all(d) or False)

    # Отрицательная проверка: появления не ждём. Обёртка в кортеж делает
    # условие всегда истинным, поэтому until вернёт результат уже на первом
    # опросе — даже когда совпадений нет.
    (found,) = waiter.until(lambda d: (_collect_all(d),))
    return found


def _as_list(elements):
    """Нормализует вход в список элементов (None остаётся None)."""
    if elements is None:
        return None
    if isinstance(elements, (list, tuple)):
        return list(elements)
    return [elements]


# ============================================================
#                       ПРОВЕРКИ
# ============================================================


def _check_visible_text(
    waiter: WebDriverWait, elements, browser: DriverAPI, expected: str
):
    """
    'вижу текст' — текст должен быть ВИДИМ хотя бы в одном элементе из набора.
    Если набор пуст (None) — ищем любой видимый элемент на странице.
    """
    elements = _as_list(elements)

    if elements is None:

        def _visible_somewhere(d):
            for el in d.find_elements(By.XPATH, "//*"):
                try:
                    if el.is_displayed() and expected in el.text:
                        return el
                except WebDriverException:
                    continue
            return False

        try:
            waiter.until(_visible_somewhere)
        except TimeoutException:
            raise AssertionError(
                f"{_bdd_step_prefix()}Ожидался видимый текст {expected!r} на странице, "
                f"но он не найден ни в одном видимом элементе."
            ) from None
        return

    def _any_visible(d):
        for el in elements:
            try:
                tag = el.tag_name.lower()
                if tag == "title":
                    # <title> не is_displayed — проверяем textContent
                    if expected in (el.get_attribute("textContent") or ""):
                        return el
                else:
                    if el.is_displayed() and expected in (el.text or ""):
                        return el
            except WebDriverException:
                continue
        return False

    try:
        waiter.until(_any_visible)
    except TimeoutException:
        samples = []
        for el in elements:
            try:
                samples.append(
                    {
                        "tag": el.tag_name,
                        "displayed": el.is_displayed(),
                        "text": el.text,
                        "html": (el.get_attribute("outerHTML") or "")[:300],
                    }
                )
            except WebDriverException:
                samples.append({"tag": "<недоступен>"})

        raise AssertionError(
            f"{_bdd_step_prefix()}Ожидался видимый текст {expected!r}, но он не найден.\n"
            f"  Элементов в контейнере: {len(elements)}\n"
            f"  Фактические элементы:\n" + "\n".join(f"    - {s}" for s in samples)
        ) from None


def _check_source_text(browser: DriverAPI, elements, expected: str):
    """
    'есть текст' — текст должен присутствовать в исходнике HTML
    хотя бы одного элемента из набора.
    Если набор пуст (None) — проверяем весь page_source.
    """
    elements = _as_list(elements)

    if elements is None:
        html = browser.driver.page_source or ""
        if expected not in html:
            raise AssertionError(
                f"{_bdd_step_prefix()}Текст {expected!r} не найден в page_source. "
                f"Фрагмент: {html[:500]!r}"
            )
        return

    for el in elements:
        html = el.get_attribute("outerHTML") or ""
        if expected in html:
            return

    # Не нашли — собираем диагностику: что реально есть в элементах
    texts = []
    samples = []
    for el in elements:
        try:
            texts.append(
                {
                    "tag": el.tag_name,
                    "text": (
                        el.get_attribute("textContent")
                        if el.tag_name.lower() == "title"
                        else el.text
                    ),
                }
            )
        except WebDriverException:
            texts.append({"tag": "<недоступен>", "text": None})
        try:
            samples.append((el.get_attribute("outerHTML") or "")[:500])
        except WebDriverException:
            samples.append("<недоступен>")

    raise AssertionError(
        f"{_bdd_step_prefix()}Текст {expected!r} не найден ни в одном из {len(elements)} элементов.\n"
        f"  Фактические тексты: {texts!r}\n"
        f"  HTML-фрагменты:\n" + "\n".join(f"    - {s}" for s in samples)
    )


def _check_no_text(browser: DriverAPI, elements, expected: str):
    """
    'нет текста' — текст НЕ должен встречаться ни в одном элементе набора.
    Пустой набор (в т.ч. ``[]`` после 'нет элемента ...') означает,
    что текст не должен встречаться на всей странице.
    """
    elements = _as_list(elements)

    if not elements:
        html = browser.driver.page_source or ""
        if expected in html:
            # Диагностика: покажем, в каком месте page_source встретился текст
            idx = html.find(expected)
            fragment = html[max(0, idx - 200) : idx + len(expected) + 200]
            raise AssertionError(
                f"{_bdd_step_prefix()}На странице не должно быть текста {expected!r}, но он найден.\n"
                f"  Фрагмент page_source: {fragment!r}"
            )
        return

    for el in elements:
        html = el.get_attribute("outerHTML") or ""
        if expected in html:
            # Диагностика: покажем, в каком элементе и фрагмент
            try:
                text = (
                    el.get_attribute("textContent")
                    if el.tag_name.lower() == "title"
                    else el.text
                )
            except WebDriverException:
                text = None
            idx = html.find(expected)
            fragment = html[max(0, idx - 200) : idx + len(expected) + 200]
            raise AssertionError(
                f"{_bdd_step_prefix()}Текст {expected!r} не должен встречаться, но найден.\n"
                f"  Элемент: tag={el.tag_name!r}, text={text!r}\n"
                f"  Фрагмент outerHTML: {fragment!r}"
            )


def _assert_absent(waiter: WebDriverWait, by, value, describe: str) -> None:
    """Ждёт, пока элементы (by, value) исчезнут/отсутствуют, иначе падает."""
    try:
        waiter.until(lambda d: not d.find_elements(by, value))
    except TimeoutException:
        raise AssertionError(
            f"{_bdd_step_prefix()}Ожидалось отсутствие {describe}, но элемент найден."
        ) from None


def _assert_no_element_with_text(
    waiter: WebDriverWait, by, value: str, tag: str | None, expected: str
) -> None:
    """Ждёт, пока на странице не останется элемента (by, value), внутри
    которого (или в самом элементе, если tag не задан) есть текст expected.

    Отсутствие самого контейнера — валидный результат (в отличие от правила
    'в элементе с id=…; в тэге …; нет текста …', которое ЖДЁТ контейнер).
    """
    where = f"{by}={value!r}" + (f" > {tag}" if tag else "")

    def _absent(driver) -> bool:
        for container in driver.find_elements(by, value):
            candidates = (
                container.find_elements(By.TAG_NAME, tag) if tag else [container]
            )
            for el in candidates:
                if expected in (el.get_attribute("outerHTML") or ""):
                    return False
        return True

    try:
        waiter.until(_absent)
    except TimeoutException:
        raise AssertionError(
            f"{_bdd_step_prefix()}Ожидалось отсутствие элемента {where} с текстом {expected!r}, "
            f"но он найден."
        ) from None


def _check_attribute(waiter: WebDriverWait, elements, attr_name: str, expected: str):
    """
    Ждёт, пока значение атрибута ХОТЯ БЫ У ОДНОГО элемента из набора
    будет содержать expected. Регистр значения важен.
    Проверка видимости (is_displayed) для атрибутов НЕ выполняется.
    """
    elements = _as_list(elements)
    if elements is None:
        raise AssertionError(
            f"{_bdd_step_prefix()}Атрибут нельзя проверять без элемента-контейнера"
        )

    def _any_attr_ok(d):
        for el in elements:
            val = el.get_attribute(attr_name)
            if val is not None and expected in val:
                return el
        return False

    waiter.until(_any_attr_ok)


# ============================================================
#                    ОСНОВНОЙ ШАГ
# ============================================================


@then(parsers.parse("на странице {rules}"))
def page_checker(
    users: Users, url_for: Callable[[str], str], static: Callable[..., str], rules: str
):
    """
    Примеры правил (разделяются '→'):

        в элементе с id=id_list_table → в тэге tr →
            есть текст "1: Buy peacock feathers" без кавычек

        в тэге title → вижу "To-Do" без кавычек

        в элементе с id=id_new_item → атрибут placeholder →
            есть текст "Введите to-do элемент" без кавычек

        я вижу текст "Контакты" → вижу "Главная"

        есть тэг h1

        есть элемент с id=element_id

        есть элемент с id=id_list_table → в тэге tr →
            есть текст "1: Buy peacock feathers" без кавычек

        в тэге h1 → Alice видит текст "Start a new To-Do list" без кавычек

        в тэге h1 → я вижу текст "Контакты" без кавычек

    Отрицательные правила:

        нет тэга table

        нет элемента с id=id_list_table → в тэге tr →
            нет текста "1: Buy peacock feathers" без кавычек

    Отрицательные правила-«цепочки» (команда может состоять из нескольких
    звеньев, разделённых '→'):

        нет элемента с id=id_list_table → с тэгом tr →
            с текстом "1: Buy peacock feathers" без кавычек

        нет тэга tr → с текстом "1: Buy peacock feathers" без кавычек

        нет элемента с id=id_list_table → с текстом "1: ..." без кавычек
    """

    session = users.current
    browser = session.browser
    waiter = session.waiter

    # Накапливаем цепочку локаторов, а не WebElement'ы:
    # элементы ищем в той сессии, в которой выполняется проверка.
    locators: list[tuple[str, str]] = []
    attr_name = None  # целевой атрибут (если задан)
    chain = None  # активная команда-цепочка
    last_locator_desc: str | None = None  # исходное правило-локатор для диагностики

    # Если среди правил есть отрицательная проверка текста ('нет текста ...'),
    # вложенные локаторы ищутся «мягко»: отсутствие совпадений (например, пустая
    # таблица без строк <tr>) — нормальный результат, а не ошибка.
    any(
        _parse_negative_text(r.strip()) is not None
        for r in rules.split("→")
        if r.strip()
    )

    rules = _resolve_placeholders(rules, {"url_for": url_for, "static": static})

    def _find_by_locators(
        target_waiter: WebDriverWait,
        locs: list[tuple[str, str]],
        *,
        require: bool = True,
    ):
        """Ищет элементы по цепочке локаторов в ОДНОЙ сессии.

        locs — список (by, value) от внешнего контейнера к внутреннему.
        Если locs пуст — возвращает None (вся страница).
        require=False — не ждёт появления (для отрицательных проверок).
        """
        if not locs:
            return None
        parents = None
        for by, value in locs:
            parents = _find_all_in(target_waiter, parents, by, value, require=require)
            if not parents:
                # Для require=True _find_all_in уже бросит TimeoutException,
                # сюда попадём только при require=False.
                return []
        return parents

    for raw_rule in rules.split("→"):
        rule = raw_rule.strip()
        if not rule:
            continue

        # 0.1) уточняющий локатор внутри уже найденного контейнера:
        #      'с class=error_flash_message' / 'с id=foo'
        with_id = _parse_with_id(rule)
        with_name = _parse_with_name(rule)
        with_class = _parse_with_class(rule)
        if any([with_class, with_id, with_name]):
            by, value = (
                (By.ID, with_id)
                if with_id
                else (By.NAME, with_name) if with_name else (By.CLASS_NAME, with_class)
            )
            locators.append((by, value))
            last_locator_desc = rule
            continue

        # 0) продолжение команды-цепочки: 'с тэгом ...' / 'с текстом ...'
        if chain is not None:
            tag = _parse_with_tag(rule)
            if tag is not None:
                chain["tag"] = tag
                continue
            text = _parse_with_text(rule)
            if text is not None:
                _assert_no_element_with_text(
                    waiter, chain["by"], chain["value"], chain["tag"], text
                )
                chain = None
                locators = []
                last_locator_desc = None
                continue
            _assert_absent(waiter, chain["by"], chain["value"], chain["describe"])
            chain = None

        # 0.5) старт команды-цепочки: 'нет элемента с id=X'
        negative_id = _parse_negative_element_id(rule)
        if negative_id is not None:
            chain = {
                "by": By.ID,
                "value": negative_id,
                "describe": f"элемента {negative_id!r}",
                "tag": None,
            }
            last_locator_desc = rule
            continue

        # 0.6) старт команды-цепочки: 'нет тэга X'
        negative_tag = _parse_negative_tag(rule)
        if negative_tag is not None:
            chain = {
                "by": By.TAG_NAME,
                "value": negative_tag,
                "describe": f"тэга {negative_tag!r}",
                "tag": None,
            }
            last_locator_desc = rule
            continue

        # 0.7) прочие отрицания: 'нет элемента с классом/css ...'
        negative_existence = _parse_negative_existence(rule)
        if negative_existence is not None:
            by, value = negative_existence
            _assert_absent(waiter, by, value, f"элемента {value!r}")
            last_locator_desc = rule
            continue

        # 0.8) локатор по атрибуту: 'в meta-элементе rel=canonical'
        attr_locator = _parse_attr_locator(rule)
        if attr_locator is not None:
            locators.append(attr_locator)
            last_locator_desc = rule
            continue

        # 1) локатор — добавляем в цепочку
        locator = _parse_locator(rule)
        if locator is not None:
            locators.append(locator)
            last_locator_desc = rule
            continue

        # 1.5) проверка наличия элемента — тоже добавляем в цепочку
        existence = _parse_existence(rule)
        if existence is not None:
            locators.append(existence)
            last_locator_desc = rule
            continue

        # 1.6) 'вижу элемент ...' / 'вижу тэг ...' — проверка видимости в текущей сессии
        visible_element = _parse_visible_element(rule)
        if visible_element is not None:
            by, value = visible_element
            _check_element_visible(waiter, by, value)
            locators = []
            attr_name = None
            last_locator_desc = None
            continue

        # 1.7) 'не вижу элемент ...' / 'не вижу тэг ...' — проверка невидимости
        not_visible_element = _parse_not_visible_element(rule)
        if not_visible_element is not None:
            by, value = not_visible_element
            _check_element_not_visible(waiter, by, value)
            locators = []
            attr_name = None
            last_locator_desc = None
            continue

        # 2) атрибут?
        attr = _parse_attribute(rule)
        if attr is not None:
            attr_name = attr
            continue

        # 2.5) отрицание текста: 'нет текста ...'
        negative_text = _parse_negative_text(rule)
        if negative_text is not None:
            cur_elements = _find_by_locators(waiter, locators, require=False)
            _check_no_text(browser, cur_elements, negative_text)
            locators = []
            attr_name = None
            last_locator_desc = None
            continue

        # 2.6) проверка значения атрибута: 'есть href=http://...'
        attr_value = _parse_attr_value(rule)
        if attr_value is not None:
            attr_name, expected = attr_value
            cur_elements = _find_by_locators(waiter, locators)
            _check_attribute_equals(
                waiter,
                cur_elements,
                attr_name,
                expected,
                locator_desc=last_locator_desc,
            )
            locators = []
            attr_name = None
            last_locator_desc = None
            continue

        # 3.0) '<user> видит/видит текст ...' — видимый текст в сессии user
        m_user = re.match(
            r"^(\S+)\s+вид(?:и|е)т(?:\s+текст)?\b(.*)$",
            rule,
            re.IGNORECASE,
        )
        if m_user:
            user_name = m_user.group(1)
            expected = _extract_text(m_user.group(2).strip())
            user_session = users[user_name]

            # Ищем элементы в сессии пользователя, а не в текущей.
            user_elements = _find_by_locators(user_session.waiter, locators)

            _check_visible_text(
                user_session.waiter,
                user_elements,
                user_session.browser,
                expected,
            )
            locators = []
            attr_name = None
            last_locator_desc = None
            continue

        # 3.1) команда проверки (в текущей сессии)
        m = re.match(
            r"^(?:я\s+)?(есть|вижу)(?:\s+текст)?\b(.*)$",
            rule,
            re.IGNORECASE,
        )
        if m:
            command = m.group(1).lower()
            expected = _extract_text(m.group(2).strip())
            cur_elements = _find_by_locators(waiter, locators)

            if attr_name is not None:
                if cur_elements is None:
                    raise AssertionError(
                        f"{_bdd_step_prefix()}Правило 'атрибут {attr_name}' указано без элемента-контейнера"
                    )
                _check_attribute(waiter, cur_elements, attr_name, expected)
            elif command == "вижу":
                _check_visible_text(waiter, cur_elements, browser, expected)
            else:  # 'есть'
                _check_source_text(browser, cur_elements, expected)

            locators = []
            attr_name = None
            last_locator_desc = None
            continue

        raise AssertionError(f"{_bdd_step_prefix()}Неизвестное правило: {rule!r}")

    if chain is not None:
        _assert_absent(waiter, chain["by"], chain["value"], chain["describe"])
