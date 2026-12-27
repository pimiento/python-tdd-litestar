"""todos.text ge 1

Revision ID: 56a443b00dda
Revises: 13a5a937cf5f
Create Date: 2026-12-26 15:27:43.987561

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "56a443b00dda"
down_revision: str | Sequence[str] | None = "13a5a937cf5f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("todos", schema=None) as batch_op:
        batch_op.create_check_constraint(
            "ck_todos_text_not_empty",
            "length(text) >= 1",
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("todos", schema=None) as batch_op:
        batch_op.drop_constraint("ck_todos_text_not_empty", type_="check")
