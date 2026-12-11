from collections.abc import AsyncIterator

import pytest
from bs4 import BeautifulSoup
from db.todo import Base, Todo, TodoRepository
from models.todo import TodoItem
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool, StaticPool


@pytest.fixture(scope="session")
async def home_page_url(url_for) -> str:
    return url_for("index")


@pytest.fixture(scope="module")
async def home_page_html(aclient, home_page_url) -> str:
    response = await aclient.get(home_page_url)
    return response.content.decode("utf8")


@pytest.fixture(scope="module")
async def home_page_soup(home_page_html) -> BeautifulSoup:
    return BeautifulSoup(home_page_html, "html.parser")


@pytest.fixture(scope="function")
async def async_session(test_db_url: str) -> AsyncIterator[AsyncSession]:
    """Сессия, подключённая к тестовой БД из TEST_DB_URL.

    Схема создаётся при необходимости (``create_all`` идемпотентен),
    а данные очищаются перед каждым тестом, чтобы результат не зависел
    от предыдущих прогонов.
    """
    url = make_url(test_db_url)
    engine_kwargs: dict = {"echo": False, "poolclass": NullPool}

    if url.get_backend_name() == "sqlite":
        engine_kwargs["connect_args"] = {"check_same_thread": False}
        # Для in-memory SQLite нужен StaticPool: иначе каждое соединение
        # получит собственную пустую базу.
        if url.database in (None, "", ":memory:"):
            engine_kwargs["poolclass"] = StaticPool

    engine = create_async_engine(url, **engine_kwargs)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        for table in reversed(Base.metadata.sorted_tables):
            await conn.execute(table.delete())

    async_session_maker = async_sessionmaker(
        engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )

    try:
        async with async_session_maker() as session:
            yield session
            await session.rollback()
    finally:
        await engine.dispose()


async def save_todo(session: AsyncSession, dto: TodoItem) -> Todo:
    """Сохраняет DTO через репозиторий, возвращает ORM-объект."""
    repository = TodoRepository(session=session)
    return await repository.add(Todo(text=dto.text))


async def test_home_page_starts_with_html(home_page_html):
    assert home_page_html.lstrip().startswith("<html>")


async def test_home_page_ends_with_html(home_page_html):
    assert home_page_html.rstrip().endswith("</html>")


async def test_home_page_contains_title(home_page_soup):
    title = home_page_soup.find("title")
    assert title
    assert "To-Do lists" == title.text


async def test_renders_input(home_page_soup):
    input = home_page_soup.find("input", attrs={"name": "item_text"})
    assert input, home_page_soup.html


async def test_renders_form(home_page_soup):
    form = home_page_soup.find("form", id="id_new_item_form")
    assert form
    assert form.get("method", "").upper() == "POST"


async def test_form_csrf(_aclient, home_page_url):
    _ = await _aclient.get(home_page_url)
    # Ищем первую csrftoken-куку вручную, чтобы обойти CookieConflict
    csrf: str = _aclient.cookies.get("csrftoken", "")
    assert csrf


async def test_post_csrf_403(aclient, home_page_url):
    result = await aclient.post(home_page_url, headers={})
    assert result.status_code == 403


async def test_two_saves_create_two_rows(async_session: AsyncSession):
    dto1 = TodoItem(text="Первая задача")
    dto2 = TodoItem(text="Вторая задача")

    obj1 = await save_todo(async_session, dto1)
    obj2 = await save_todo(async_session, dto2)

    assert obj1.id != obj2.id
    assert obj1.id > 0 and obj2.id > 0

    repository = TodoRepository(session=async_session)

    rows = await repository.list()
    assert len(rows) == 2
    assert rows[0].text == dto1.text
    assert rows[1].text == dto2.text

    # Бонус: репозиторий умеет и счётчик
    assert await repository.count() == 2
