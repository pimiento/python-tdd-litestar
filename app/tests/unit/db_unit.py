import pytest
from advanced_alchemy.exceptions import IntegrityError as AAIntegrityError
from db import List, ListRepository, Todo, TodoRepository


async def get_todos(todo_repository: TodoRepository):
    return [t.text for t in await todo_repository.get_many()]


async def test_two_saves_create_two_rows(
    list_repository: ListRepository, todo_repository: TodoRepository, rand_text
):
    mylist = await list_repository.add(List())

    # Создаём и сохраняем по одному: присвоение todo_list=mylist сразу
    # кладёт Todo в mylist.todos (back_populates). Если держать в коллекции
    # ещё не добавленный в сессию объект, flush первого Todo споткнётся о
    # него с SAWarning «not in session, add operation along 'List.todos'…».
    dto1 = Todo(text=rand_text(), todo_list=mylist)
    obj1 = await todo_repository.add(dto1)

    dto2 = Todo(text=rand_text(), todo_list=mylist)
    obj2 = await todo_repository.add(dto2)

    saved_list = await list_repository.get_one_or_none()
    assert saved_list.id == mylist.id

    assert obj1.id != obj2.id

    rows = await todo_repository.list()
    assert len(rows) == 2, await get_todos(todo_repository)
    assert rows[0].text == dto1.text
    assert rows[0].todo_list == mylist
    assert rows[1].text == dto2.text
    assert rows[1].todo_list == mylist

    # Бонус: репозиторий умеет и счётчик
    assert await todo_repository.count() == 2


async def test_cannot_save_empty_list_items(
    todo_repository, list_repository, assert_integrity_error
):
    """
    Убедимся, что это именно наш constraint, а не FK/другое.
    Пустой text должен отвергаться CHECK constraint'ом.
    """
    mylist = await list_repository.add(List())
    with pytest.raises(AAIntegrityError) as exc_info:
        await todo_repository.add(Todo(text="", todo_list=mylist))
    assert_integrity_error(exc_info, "CHECK")
    assert "ck_todos_text_not_empty" in str(exc_info.value.__cause__)


async def test_cannot_save_null_list_items(
    todo_repository, list_repository, assert_integrity_error
):
    mylist = await list_repository.add(List())
    with pytest.raises(AAIntegrityError) as exc_info:
        await todo_repository.add(Todo(text=None, todo_list=mylist))
    assert_integrity_error(exc_info, "NOT NULL")
