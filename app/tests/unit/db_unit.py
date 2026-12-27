import pytest
from advanced_alchemy.exceptions import IntegrityError as AAIntegrityError
from db import List, ListRepository, Todo, TodoRepository
from db.errors import ValidationError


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


# --- *_checked обёртки: нарушение известного constraint → ValidationError ---


async def test_add_checked_reports_duplicate(
    todo_repository, list_repository, rand_text
):
    mylist = await list_repository.add(List())
    text = rand_text()
    await todo_repository.add_checked(
        Todo(text=text, list_id=mylist.id), auto_commit=True
    )

    with pytest.raises(ValidationError) as exc_info:
        await todo_repository.add_checked(
            Todo(text=text, list_id=mylist.id), auto_commit=True
        )

    assert exc_info.value.errors == {"item_text": "уже есть в списке"}


async def test_add_checked_reports_empty_text(todo_repository, list_repository):
    mylist = await list_repository.add(List())

    with pytest.raises(ValidationError) as exc_info:
        await todo_repository.add_checked(Todo(text="", list_id=mylist.id))

    assert exc_info.value.errors == {"item_text": "элемент списка не может быть пустым"}


async def test_add_many_checked_reports_duplicate(
    todo_repository, list_repository, rand_text
):
    mylist = await list_repository.add(List())
    text = rand_text()
    with pytest.raises(ValidationError) as exc_info:
        await todo_repository.add_many_checked(
            [
                Todo(text=text, list_id=mylist.id),
                Todo(text=text, list_id=mylist.id),
            ],
            auto_commit=True,
        )

    assert exc_info.value.errors["item_text"] == "уже есть в списке"


async def test_can_save_same_item_to_different_lists(
    todo_repository, list_repository, rand_text
):
    text = rand_text()
    l1 = await list_repository.add(List())
    l2 = await list_repository.add(List())
    i1, i2 = await todo_repository.add_many_checked(
        [Todo(text=text, todo_list=l1), Todo(text=text, todo_list=l2)]
    )
    assert i1
    assert i2
    assert (await todo_repository.count()) == 2


async def test_update_checked_reports_duplicate(
    todo_repository, list_repository, rand_text
):
    mylist = await list_repository.add(List())
    text1 = rand_text()
    text2 = rand_text()
    await todo_repository.add_checked(
        Todo(text=text1, list_id=mylist.id), auto_commit=True
    )
    second = await todo_repository.add_checked(
        Todo(text=text2, list_id=mylist.id), auto_commit=True
    )

    second.text = text1
    with pytest.raises(ValidationError) as exc_info:
        await todo_repository.update_checked(second, auto_commit=True)

    assert exc_info.value.errors["item_text"] == "уже есть в списке"


async def test_upsert_checked_reports_duplicate(
    todo_repository, list_repository, rand_text
):
    mylist = await list_repository.add(List())
    text1 = rand_text()
    text2 = rand_text()
    await todo_repository.add_checked(
        Todo(text=text1, list_id=mylist.id), auto_commit=True
    )
    second = await todo_repository.add_checked(
        Todo(text=text2, list_id=mylist.id), auto_commit=True
    )

    second.text = text1
    with pytest.raises(ValidationError) as exc_info:
        await todo_repository.upsert_checked(second, auto_commit=True)

    assert exc_info.value.errors["item_text"] == "уже есть в списке"
