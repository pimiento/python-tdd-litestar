from litestar.plugins.sqlalchemy import repository
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class Todo(Base):
    __tablename__ = "todos"  # type: ignore[assignment]

    text: Mapped[str] = mapped_column(String, nullable=False)


class TodoRepository(repository.SQLAlchemyAsyncRepository[Todo]):
    model_type = Todo
