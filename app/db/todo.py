import uuid
from typing import TYPE_CHECKING, Annotated, ClassVar

from i18n import N_
from litestar.dto import DTOConfig
from litestar.plugins.sqlalchemy import SQLAlchemyDTO
from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BaseRepository, BaseStruct

if TYPE_CHECKING:
    from .list import List


class Todo(Base):
    __tablename__ = "todos"  # type: ignore[assignment]

    text: Mapped[str] = mapped_column(String, nullable=False)
    list_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lists.id"), nullable=False)
    todo_list: Mapped[List] = relationship(back_populates="todos")

    __table_args__ = (
        CheckConstraint("length(text) >= 1", name="ck_todos_text_not_empty"),
        UniqueConstraint("text", "list_id", name="uq_todos_text_list_id"),
    )

    # Ограничения, которые BaseRepository превращает в понятные flash-ошибки.
    __constraint_errors__: ClassVar[dict[str, tuple[str, str]]] = {
        "ck_todos_text_not_empty": (
            "item_text",
            N_("элемент списка не может быть пустым"),
        ),
        "uq_todos_text_list_id": (
            "item_text",
            N_("уже есть в списке"),
        ),
    }


class TodoRepository(BaseRepository[Todo]):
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
            # N_ помечает строку для pybabel; перевод сделает шаблон
            # ({{ _(errors[name]) }}) по текущей локали запроса.
            return (False, N_("элемент списка не может быть пустым"))
        return (True, None)

    @property
    def cleaned_text(self) -> str:
        """Текст без пробелов по краям — его и пишем в базу."""
        return self.item_text.strip()
