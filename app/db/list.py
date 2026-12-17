from typing import TYPE_CHECKING

from litestar.plugins.sqlalchemy import repository
from sqlalchemy.orm import Mapped, relationship

from .base import Base

if TYPE_CHECKING:
    from .todo import Todo


class List(Base):
    __tablename__ = "lists"

    todos: Mapped[list["Todo"]] = relationship(
        back_populates="todo_list",
        cascade="all, delete-orphan",
    )


class ListRepository(repository.SQLAlchemyAsyncRepository):
    model_type = List
