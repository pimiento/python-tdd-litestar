"""unique todo text per list

Revision ID: 2a1cd615963e
Revises: 56a443b00dda
Create Date: 2026-12-27 15:32:23.241824

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2a1cd615963e"
down_revision: str | Sequence[str] | None = "56a443b00dda"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Добавляем уникальность пары (text, list_id) у todos."""
    # batch_alter_table нужен для SQLite (пересоздание таблицы); на
    # PostgreSQL это обычный ALTER TABLE ADD CONSTRAINT.
    with op.batch_alter_table("todos", schema=None) as batch_op:
        batch_op.create_unique_constraint(
            "uq_todos_text_list_id", ["text", "list_id"]
        )


def downgrade() -> None:
    """Убираем уникальность пары (text, list_id)."""
    with op.batch_alter_table("todos", schema=None) as batch_op:
        batch_op.drop_constraint("uq_todos_text_list_id", type_="unique")
