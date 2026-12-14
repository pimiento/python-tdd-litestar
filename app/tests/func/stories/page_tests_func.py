import re
from collections.abc import AsyncIterator, Callable

import httpx
from main import app
from pytest_bdd import given, parsers, scenarios, then, when
from selenium.common.exceptions import (NoSuchElementException,
                                        StaleElementReferenceException,
                                        WebDriverException)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from splinter.driver import DriverAPI

scenarios("../")


def cleaner(expected_text: str) -> str:
    """очищает текст от кавычек"""
    return expected_text.replace('"', "").replace("'", "")


@given(
    parsers.parse("я захожу на страницу {page_name}"),
)
def get_page(browser: DriverAPI, url_for: Callable[[str], str], page_name: str):
    """заходим по адресу page_name"""
    browser.visit(url_for(page_name))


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
    browser: DriverAPI,
    url_for: Callable[[str], str],
    page_name: str,
    param_name: str,
    param_value: str,
):
    """заходим по адресу page_name + param"""
    browser.visit(url_for(page_name, **{param_name: param_value}))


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
#                   ПОИСК ЭЛЕМЕНТА
# ============================================================


def _find_all_in(waiter: WebDriverWait, parents, by, value):
    """
    Ждёт появления хотя бы одного элемента (by, value) внутри parents
    (или на странице, если parents is None) и возвращает СПИСОК всех найденных.

    parents может быть:
      - None              → ищем по всей странице;
      - список элементов  → ищем внутри каждого, результаты объединяем
                            (с сохранением порядка и без дублей по id элемента).
    """
    if parents is not None and not isinstance(parents, (list, tuple)):
        parents = [parents]

    def _all_present(d):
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

        return found if found else False

    return waiter.until(_all_present)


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
def page_checker(browser: DriverAPI, waiter: WebDriverWait, rules: str):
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
    """

    elements = None  # накопленный список контейнеров (None = вся страница)
    attr_name = None  # целевой атрибут (если задан)

    for raw_rule in rules.split(";"):
        rule = raw_rule.strip()
        if not rule:
            continue

        # 1) локатор — ищем ВСЕ совпадения
        locator = _parse_locator(rule)
        if locator is not None:
            by, value = locator
            elements = _find_all_in(waiter, elements, by, value)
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
