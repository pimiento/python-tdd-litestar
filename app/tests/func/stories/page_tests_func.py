import re
from collections.abc import AsyncIterator, Callable

import httpx
import pytest
from main import app
from pytest_bdd import given, parsers, scenarios, then, when
from selenium.common.exceptions import (NoSuchElementException,
                                        StaleElementReferenceException,
                                        TimeoutException, WebDriverException)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from splinter.driver import DriverAPI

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
                WebDriverWait(browser.driver, timeout=self._wait_seconds),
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
                f"Пользователь {name!r} ещё не заходил ни на одну страницу"
            ) from None

    def reset_current(self) -> None:
        """Переключает контекст обратно на общий браузер."""
        self.current = self._default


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

    def make_browser(name: str) -> DriverAPI:
        parent = _user_browser_parents.setdefault(name, _user_parent(name))
        return browser_instance_getter(request, parent)

    return Users(
        default_browser=browser,
        default_waiter=waiter,
        make_browser=make_browser,
        wait_seconds=wait_seconds,
    )


# ============================================================
#                        ШАГИ: GIVEN
# ============================================================


@given(
    parsers.parse("я захожу на страницу {page_name}"),
)
def get_page(users: Users, url_for: Callable[[str], str], page_name: str):
    """заходим по адресу page_name"""
    users.reset_current()
    users.current.browser.visit(url_for(page_name))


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
            f"Favicon недоступен: {favicon_url} вернул {resp.status_code}"
        )


@given(
    parsers.parse(
        "я захожу на страницу {page_name} с параметром {param_name}={param_value}"
    ),
)
def get_page(
    users: Users,
    url_for: Callable[[str], str],
    page_name: str,
    param_name: str,
    param_value: str,
):
    """заходим по адресу page_name + param"""
    users.reset_current()
    users.current.browser.visit(url_for(page_name, **{param_name: param_value}))


@given(parsers.parse("пользователь {user} заходит на страницу {page_name}"))
def user_visits_page(
    users: Users, url_for: Callable[[str], str], user: str, page_name: str
):
    """Пользователь user открывает страницу page_name в собственной сессии."""
    users.login(user).browser.visit(url_for(page_name))


# ============================================================
#                        ШАГИ: WHEN
# ============================================================


@when(parsers.parse("я ввожу в элемент с id={elem_id} текст {input_text}"))
@given(parsers.parse("я ввожу в элемент с id={elem_id} текст {input_text}"))
def enter_text_into_id(
    browser: DriverAPI, waiter: WebDriverWait, elem_id: str, input_text: str
):
    _enter_text(waiter, elem_id, input_text)


@when(parsers.parse("я ввожу в элемент с id={elem_id} текст {input_text} без кавычек"))
@given(parsers.parse("я ввожу в элемент с id={elem_id} текст {input_text} без кавычек"))
def enter_quotted_text_into_id(
    browser: DriverAPI, waiter: WebDriverWait, elem_id: str, input_text: str
):
    _enter_text(waiter, elem_id, cleaner(input_text))


@when(
    parsers.parse(
        "{user} вводит в элемент с id={elem_id} текст {input_text} без кавычек"
    )
)
def user_enters_quotted_text(
    users: Users, user: str, elem_id: str, input_text: str
):
    """Пользователь user вводит текст в поле своей сессии и отправляет форму."""
    session = users.get(user)
    _enter_text(session.waiter, elem_id, cleaner(input_text))


def _enter_text(waiter: WebDriverWait, elem_id: str, text: str) -> None:
    """Вводит текст в поле и отправляет форму, дожидаясь смены страницы.

    ``element.submit()`` запускает навигацию асинхронно. Если сразу после него
    искать элемент заново (как делает следующий шаг), WebDriver может вернуть
    элемент ещё не заменённой страницы — он тут же станет «устаревшим», и
    следующий ``send_keys`` упадёт с StaleElementReferenceException. Поэтому
    явно ждём, пока элемент прежней страницы отсоединится от DOM.
    """
    element = waiter.until(EC.presence_of_element_located((By.ID, elem_id)))
    element.send_keys(text)
    element.submit()
    _wait_until_detached(waiter, element)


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


# ============================================================
#                        ШАГИ: THEN (АДРЕС)
# ============================================================


def _clean_regex(pattern: str) -> str:
    """Убирает кавычки и префикс ``r`` из регулярного выражения шага."""
    return cleaner(pattern).removeprefix("r")


@then(parsers.parse("адрес страницы соответствует {pattern}"))
def check_url_matches(users: Users, pattern: str):
    """Проверяет, что адрес текущей страницы соответствует регулярному выражению."""
    regex = _clean_regex(pattern)
    url = users.current.browser.url
    if re.search(regex, url) is None:
        raise AssertionError(
            f"Адрес {url!r} не соответствует регулярному выражению {regex!r}"
        )


@then(parsers.parse("адрес страницы {user_a} не равен адресу страницы {user_b}"))
def check_urls_differ(users: Users, user_a: str, user_b: str):
    """Проверяет, что у двух пользователей разные адреса."""
    url_a = users[user_a].browser.url
    url_b = users[user_b].browser.url
    if url_a == url_b:
        raise AssertionError(
            f"Ожидались разные адреса, но у {user_a} и {user_b} — {url_a!r}"
        )


# ============================================================
#                      ВСПОМОГАТЕЛЬНОЕ
# ============================================================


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
        re.compile(
            r"""^нет\s+элемента\s+с\s+классом\s+(['"]?)([^'"]+?)\1\s*$"""
        ),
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
            except Exception:
                items = []
            for el in items:
                try:
                    key = el.id
                except Exception:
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
                except Exception:
                    continue
            return False

        waiter.until(_visible_somewhere)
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
            except Exception:
                continue
        return False

    waiter.until(_any_visible)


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
                f"Текст {expected!r} не найден в page_source. "
                f"Фрагмент: {html[:500]!r}"
            )
        return

    for el in elements:
        html = el.get_attribute("outerHTML") or ""
        if expected in html:
            return

    sample = ""
    if elements:
        sample_lst = []
        for i in range(len(elements)):
            N: int = 500
            sample_lst.append((elements[i].get_attribute("outerHTML") or "")[:N])
        sample = "\n".join(sample_lst)
    raise AssertionError(
        f"Текст {expected!r} не найден ни в одном из {len(elements)} элементов. "
        f"Элементы: {sample!r}"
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
            raise AssertionError(
                f"На странице не должно быть текста {expected!r}, но он найден."
            )
        return

    for el in elements:
        html = el.get_attribute("outerHTML") or ""
        if expected in html:
            raise AssertionError(
                f"Текст {expected!r} не должен встречаться, но найден."
            )


def _assert_absent(waiter: WebDriverWait, by, value, describe: str) -> None:
    """Ждёт, пока элементы (by, value) исчезнут/отсутствуют, иначе падает."""
    try:
        waiter.until(lambda d: not d.find_elements(by, value))
    except TimeoutException:
        raise AssertionError(
            f"Ожидалось отсутствие {describe}, но элемент найден."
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
                container.find_elements(By.TAG_NAME, tag)
                if tag
                else [container]
            )
            for el in candidates:
                if expected in (el.get_attribute("outerHTML") or ""):
                    return False
        return True

    try:
        waiter.until(_absent)
    except TimeoutException:
        raise AssertionError(
            f"Ожидалось отсутствие элемента {where} с текстом {expected!r}, "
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
        raise AssertionError("Атрибут нельзя проверять без элемента-контейнера")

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
def page_checker(users: Users, rules: str):
    """
    Примеры правил (разделяются ';'):

        в элементе с id=id_list_table; в тэге tr;
            есть текст "1: Buy peacock feathers" без кавычек

        в тэге title; вижу "To-Do" без кавычек

        в элементе с id=id_new_item; атрибут placeholder;
            есть текст "Введите to-do элемент" без кавычек

        я вижу текст "Контакты"; вижу "Главная"

        есть тэг h1

        есть элемент с id=element_id

        есть элемент с id=id_list_table; в тэге tr;
            есть текст "1: Buy peacock feathers" без кавычек

    Отрицательные правила:

        нет тэга table

        нет элемента с id=id_list_table; в тэге tr;
            нет текста "1: Buy peacock feathers" без кавычек

    Отрицательные правила-«цепочки» (команда может состоять из нескольких
    звеньев, разделённых ';'):

        нет элемента с id=id_list_table; с тэгом tr;
            с текстом "1: Buy peacock feathers" без кавычек

        нет тэга tr; с текстом "1: Buy peacock feathers" без кавычек

        нет элемента с id=id_list_table; с текстом "1: ..." без кавычек
    """

    session = users.current
    browser = session.browser
    waiter = session.waiter

    elements = None  # накопленный список контейнеров (None = вся страница)
    attr_name = None  # целевой атрибут (если задан)
    # Активная команда-цепочка: dict(by, value, describe, tag) или None.
    # Собирается из звеньев 'нет элемента с id=…' / 'нет тэга …' [; 'с тэгом …']
    # и завершается звеном 'с текстом …' (или проверкой отсутствия в конце).
    chain = None

    # Если среди правил есть отрицательная проверка текста ('нет текста ...'),
    # вложенные локаторы ищутся «мягко»: отсутствие совпадений (например, пустая
    # таблица без строк <tr>) — нормальный результат, а не ошибка. Иначе
    # _find_all_in ждал бы появления <tr> и падал по таймауту.
    has_negative_text = any(
        _parse_negative_text(r.strip()) is not None
        for r in rules.split(";")
        if r.strip()
    )

    for raw_rule in rules.split(";"):
        rule = raw_rule.strip()
        if not rule:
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
                elements = None
                continue
            # Правило не относится к цепочке — сначала завершаем её проверкой
            # отсутствия, затем обрабатываем правило обычным путём.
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
            elements = []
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
            continue

        # 0.7) прочие отрицания: 'нет элемента с классом/css ...'
        negative_existence = _parse_negative_existence(rule)
        if negative_existence is not None:
            by, value = negative_existence
            _assert_absent(waiter, by, value, f"элемента {value!r}")
            elements = []
            continue

        # 1) локатор — ищем ВСЕ совпадения
        locator = _parse_locator(rule)
        if locator is not None:
            by, value = locator
            # Внешний контейнер (первый локатор) всё равно ждём — он должен
            # существовать. Вложенные локаторы при отрицательной проверке
            # берём как есть, не дожидаясь появления.
            require = not (has_negative_text and elements is not None)
            elements = _find_all_in(waiter, elements, by, value, require=require)
            continue

        # 1.5) проверка наличия элемента — тоже ищем все
        existence = _parse_existence(rule)
        if existence is not None:
            by, value = existence
            elements = _find_all_in(waiter, elements, by, value)
            continue

        # 2) атрибут?
        attr = _parse_attribute(rule)
        if attr is not None:
            attr_name = attr
            continue

        # 2.5) отрицание текста: 'нет текста ...'
        negative_text = _parse_negative_text(rule)
        if negative_text is not None:
            _check_no_text(browser, elements, negative_text)
            elements = None
            attr_name = None
            continue

        # 3) команда проверки
        m = re.match(
            r"^(?:я\s+)?(есть|вижу)(?:\s+текст)?\b(.*)$",
            rule,
            re.IGNORECASE,
        )
        if m:
            command = m.group(1).lower()
            expected = _extract_text(m.group(2).strip())

            if attr_name is not None:
                if elements is None:
                    raise AssertionError(
                        f"Правило 'атрибут {attr_name}' указано без элемента-контейнера"
                    )
                _check_attribute(waiter, elements, attr_name, expected)
            elif command == "вижу":
                _check_visible_text(waiter, elements, browser, expected)
            else:  # 'есть'
                _check_source_text(browser, elements, expected)

            # сбрасываем контекст после терминальной команды
            elements = None
            attr_name = None
            continue

        raise AssertionError(f"Неизвестное правило: {rule!r}")

    # Незакрытая команда-цепочка (без финального 'с текстом ...') означает
    # обычную проверку отсутствия контейнера/тэга.
    if chain is not None:
        _assert_absent(waiter, chain["by"], chain["value"], chain["describe"])
