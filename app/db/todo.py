import uuid
from typing import TYPE_CHECKING

from litestar.plugins.sqlalchemy import repository
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

if TYPE_CHECKING:
    from .list import List


class Todo(Base):
    __tablename__ = "todos"  # type: ignore[assignment]

    text: Mapped[str] = mapped_column(String, nullable=False)
    list_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("lists.id"), nullable=False
    )
    todo_list: Mapped["List"] = relationship(back_populates="todos")


class TodoRepository(repository.SQLAlchemyAsyncRepository[Todo]):
    model_type = Todo
