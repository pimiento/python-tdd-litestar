"""Пакет работы с БД.

Реэкспортирует модели, чтобы при простом импорте пакета (``import db``)
они регистрировались в ``Base.metadata``. Это нужно Alembic для
autogenerate: без импорта моделей metadata пустая, и миграция предлагает
удалить существующие таблицы вместо создания новых.

Порядок импортов важен: сначала ``base`` (определяет ``Base``), затем
модели, которые от него наследуются. Так циклических зависимостей нет.
"""

from .base import Base, BaseRepository
from .errors import ValidationError
from .list import List, ListRepository
from .todo import Todo, TodoReadDTO, TodoRepository

__all__ = [
    "Base",
    "BaseRepository",
    "List",
    "ListRepository",
    "Todo",
    "TodoReadDTO",
    "TodoRepository",
    "ValidationError",
]
