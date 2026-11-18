import re
from collections.abc import AsyncIterator, Callable

from main import app
from pytest_bdd import given, parsers, scenarios, then, when
from selenium.common.exceptions import NoSuchElementException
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
    clean_text = input_text
    element = waiter.until(EC.presence_of_element_located((By.ID, elem_id)))
    element.send_keys(clean_text)
    element.submit()


@when(parsers.parse("я ввожу в элемент с id={elem_id} текст {input_text} без кавычек"))
@given(parsers.parse("я ввожу в элемент с id={elem_id} текст {input_text} без кавычек"))
def enter_quotted_text_into_id(
    browser: DriverAPI, waiter: WebDriverWait, elem_id: str, input_text: str
):
    clean_text = cleaner(input_text)
    element = waiter.until(EC.presence_of_element_located((By.ID, elem_id)))
    element.send_keys(clean_text)
    element.submit()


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


def _find_in(waiter: WebDriverWait, parent, by, value):
    """Ждёт появления элемента (by, value) внутри parent (или на странице)."""
    if parent is None:
        return waiter.until(EC.presence_of_element_located((by, value)))

    def _child_present(d):
        children = parent.find_elements(by, value)
        return children[0] if children else False

    return waiter.until(_child_present)


# ============================================================
#                       ПРОВЕРКИ
# ============================================================


def _check_visible_text(
    waiter: WebDriverWait, element, browser: DriverAPI, expected: str
):
    """
    'вижу текст' — текст должен быть ВИДИМ.
    Если задан контейнер — ищем внутри него видимый элемент с текстом.
    Если контейнера нет — ищем по всей странице видимый элемент с текстом.
    """
    if element is not None:
        # <title> не отображается визуально — проверяем textContent напрямую
        if element.tag_name.lower() == "title":
            waiter.until(
                lambda d: expected in (element.get_attribute("textContent") or "")
            )
            return

        # ждём, пока элемент станет видимым и в нём появится текст
        waiter.until(lambda d: element.is_displayed() and expected in element.text)
        actual = element.text
        if expected not in actual:
            raise AssertionError(
                f"Текст {expected!r} не виден в элементе. Видимый текст: {actual!r}"
            )
        return

    # без контейнера — ищем любой ВИДИМЫЙ элемент, содержащий текст
    def _visible_somewhere(d):
        for el in d.find_elements(By.XPATH, "//*"):
            try:
                if el.is_displayed() and expected in el.text:
                    return el
            except Exception:
                continue
        return False

    waiter.until(_visible_somewhere)


def _check_source_text(browser: DriverAPI, element, expected: str):
    """
    'есть текст' — текст должен присутствовать в исходнике HTML.
    Если задан контейнер — проверяем outerHTML контейнера.
    Иначе — весь page_source.
    """
    if element is not None:
        html = element.get_attribute("outerHTML") or ""
    else:
        html = browser.driver.page_source or ""

    if expected not in html:
        raise AssertionError(
            f"Текст {expected!r} не найден в исходнике. " f"Фрагмент: {html[:500]!r}"
        )


def _check_attribute(waiter: WebDriverWait, element, attr_name: str, expected: str):
    """
    Ждёт, пока значение атрибута у элемента будет содержать expected.
    Регистр значения важен — сравнение регистрозависимое.
    Проверка видимости (is_displayed) для атрибутов НЕ выполняется.
    """

    def _attr_ok(d):
        val = element.get_attribute(attr_name)
        return val is not None and expected in val

    waiter.until(_attr_ok)

    actual = element.get_attribute(attr_name)
    if actual is None or expected not in actual:
        raise AssertionError(
            f"В атрибуте {attr_name!r} не найдено {expected!r}. "
            f"Значение: {actual!r}"
        )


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

    element = None  # накопленный контейнер
    attr_name = None  # целевой атрибут (если задан)

    for raw_rule in rules.split(";"):
        rule = raw_rule.strip()
        if not rule:
            continue

        # 1) локатор?
        locator = _parse_locator(rule)
        if locator is not None:
            by, value = locator
            element = _find_in(waiter, element, by, value)
            continue

        # 1.5) проверка наличия элемента? (+++ НОВОЕ)
        existence = _parse_existence(rule)
        if existence is not None:
            by, value = existence
            _find_in(waiter, element, by, value)
            # контекст НЕ сбрасываем: после этого может идти
            # '; есть текст ...' или '; атрибут ...'
            continue

        # 2) атрибут?
        attr = _parse_attribute(rule)
        if attr is not None:
            attr_name = attr
            continue

        # 3) команда проверки
        #    распознаём: есть / есть текст / я вижу / я вижу текст / вижу / вижу текст
        m = re.match(
            r"^(?:я\s+)?(есть|вижу)(?:\s+текст)?\b(.*)$",
            rule,
            re.IGNORECASE,
        )
        if m:
            command = m.group(1).lower()
            expected = _extract_text(m.group(2).strip())

            if attr_name is not None:
                if element is None:
                    raise AssertionError(
                        f"Правило 'атрибут {attr_name}' указано без элемента-контейнера"
                    )
                _check_attribute(waiter, element, attr_name, expected)
            elif command == "вижу":
                _check_visible_text(waiter, element, browser, expected)
            else:  # 'есть'
                _check_source_text(browser, element, expected)

            # сбрасываем контекст после терминальной команды
            element = None
            attr_name = None
            continue

        raise AssertionError(f"Неизвестное правило: {rule!r}")
