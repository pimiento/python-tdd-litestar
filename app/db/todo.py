import uuid
from typing import TYPE_CHECKING, Annotated

from litestar.dto import DTOConfig
from litestar.plugins.sqlalchemy import SQLAlchemyDTO, repository
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BaseStruct

if TYPE_CHECKING:
    from .list import List


class Todo(Base):
    __tablename__ = "todos"  # type: ignore[assignment]

    text: Mapped[str] = mapped_column(String, nullable=False)
    list_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lists.id"), nullable=False)
    todo_list: Mapped["List"] = relationship(back_populates="todos")


class TodoRepository(repository.SQLAlchemyAsyncRepository[Todo]):
    model_type = Todo


TodoReadDTO = SQLAlchemyDTO[
    Annotated[
        Todo,
        DTOConfig(
            exclude={
                "id",
                "created_at",
                "updated_at",
                "sa_orm_sentinel",
                "list_id",
                "todo_list",
            },
            rename_fields={"text": "item_text"},
        ),
    ]
]


class TodoWrite(BaseStruct):
    item_text: str

    def validate_item_text(self) -> tuple[bool, str | None]:
        item_text = self.item_text.strip()
        if not item_text:
            return (False, "элемент списка не может быть пустым")
        return (True, None)

    @property
    def cleaned_text(self) -> str:
        """Текст без пробелов по краям — его и пишем в базу."""
        return self.item_text.strip()
