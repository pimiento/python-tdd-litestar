from advanced_alchemy.base import UUIDv7AuditBase
from litestar.plugins.sqlalchemy import repository
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column


class Todo(UUIDv7AuditBase):
    __tablename__ = "todos"  # type: ignore[assignment]

    text: Mapped[str] = mapped_column(String, nullable=False)


class TodoRepository(repository.SQLAlchemyAsyncRepository[Todo]):
    model_type = Todo
