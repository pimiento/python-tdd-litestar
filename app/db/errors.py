"""Доменные ошибки БД и разбор нарушений ограничений.

Здесь живёт ``ValidationError`` — единый формат «ошибок для flash»
(``имя поля формы -> сообщение``), который понимает общий exception handler
приложения (см. ``app/main.py``). Репозитории (``BaseRepository``) превращают
нарушения известных constraint'ов в ``ValidationError``, чтобы контроллеры не
заводили по ``try/except`` на каждый эндпоинт.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from sqlalchemy import UniqueConstraint


class ValidationError(Exception):
    """Ошибки валидации в формате flash: имя поля формы -> сообщение.

    Поле и сообщение берутся из ``Model.__constraint_errors__`` (см.
    ``BaseRepository``). Поднимается репозиторием и ловится общим handler'ом.
    """

    def __init__(self, errors: dict[str, str]) -> None:
        self.errors = errors
        super().__init__(str(errors))


def iter_causes(exc: BaseException) -> Iterator[BaseException]:
    """Итерируется по цепочке ``__cause__``/``__context__`` без зацикливания.

    advanced_alchemy оборачивает драйверный ``sqlalchemy.exc.IntegrityError``
    в свой ``IntegrityError`` (он НЕ его подкласс), поэтому до ``orig`` с
    текстом ошибки нужно добраться по цепочке.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _error_texts(exc: BaseException) -> list[str]:
    """Собирает все тексты из цепочки исключений (сообщения и ``orig``)."""
    texts: list[str] = []
    for cause in iter_causes(exc):
        orig = getattr(cause, "orig", None)
        if orig is not None:
            texts.append(str(orig))
        texts.append(str(cause))
    return texts


def _sqlite_unique_signature(model: Any, name: str) -> str | None:
    """Строит подпись UNIQUE-нарушения в формате SQLite.

    SQLite в отличие от PostgreSQL не пишет имя ограничения — только колонки:
    ``UNIQUE constraint failed: todos.text, todos.list_id``. Берём колонки
    прямо из ``UniqueConstraint`` модели.
    """
    table = getattr(model, "__table__", None)
    if table is None:
        return None
    for constraint in table.constraints:
        if constraint.name == name and isinstance(constraint, UniqueConstraint):
            columns = ", ".join(
                f"{table.name}.{column.name}" for column in constraint.columns
            )
            return f"UNIQUE constraint failed: {columns}"
    return None


def to_validation_error(
    exc: BaseException,
    model: Any,
) -> ValidationError | None:
    """Сопоставляет нарушение ограничения с объявленным сообщением.

    ``model.__constraint_errors__``: ``имя_constraint -> (поле формы, сообщение)``.
    Возвращает ``ValidationError`` для первого совпавшего имени или ``None``,
    если нарушение не из числа объявленных (тогда его нужно пробросить как есть).

    Совпадение ищем двумя способами: по имени ограничения (PostgreSQL и
    SQLite-CHECK пишут имя) и по колоночной подписи SQLite для UNIQUE.
    """
    mapping: dict[str, tuple[str, str]] = getattr(
        model, "__constraint_errors__", {}
    )
    texts = _error_texts(exc)
    for name, (field, message) in mapping.items():
        if any(name in text for text in texts):
            return ValidationError({field: message})
        signature = _sqlite_unique_signature(model, name)
        if signature is not None and any(signature in text for text in texts):
            return ValidationError({field: message})
    return None
