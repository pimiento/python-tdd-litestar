"""list and todos relationship


Revision ID: 13a5a937cf5f
Revises: c815eb57e99c
Create Date: 2026-12-17 12:18:48.466005

"""

import uuid
from collections.abc import Sequence
from datetime import datetime

import advanced_alchemy
import sqlalchemy as sa
from advanced_alchemy.types import (
    GUID,
    ORA_JSONB,
    DateTimeUTC,
    EncryptedString,
    EncryptedText,
    JsonB,
    StoredObject,
)
from alembic import op

sa.GUID = GUID
sa.DateTimeUTC = DateTimeUTC
sa.JsonB = JsonB
sa.ORA_JSONB = ORA_JSONB
sa.EncryptedString = EncryptedString
sa.EncryptedText = EncryptedText
sa.StoredObject = StoredObject

# revision identifiers, used by Alembic.
revision: str = "13a5a937cf5f"
down_revision: str | Sequence[str] | None = "c815eb57e99c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()

    # 1. Добавляем колонку как NULLABLE: существующие строки в ``todos``
    #    не сломаются (в batch-режиме SQLite таблица пересоздаётся, поэтому
    #    NOT NULL без server_default ронял бы апгрейд на непустой БД).
    with op.batch_alter_table("todos", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "list_id", advanced_alchemy.types.guid.GUID(length=16), nullable=True
            )
        )
        batch_op.create_foreign_key(
            batch_op.f("fk_todos_list_id_lists"), "lists", ["list_id"], ["id"]
        )
        batch_op.create_index(batch_op.f("ix_todos_list_id"), ["list_id"])

    # 2. Бэкфилл «бесхозных» todos. Используем Core-таблицы с типом GUID,
    #    чтобы драйвер сам преобразовал UUID в нужный формат:
    #    BLOB(16) на SQLite и native uuid на PostgreSQL.
    todos = sa.table(
        "todos",
        sa.column("id", advanced_alchemy.types.guid.GUID(length=16)),
        sa.column("list_id", advanced_alchemy.types.guid.GUID(length=16)),
    )
    lists = sa.table(
        "lists",
        sa.column("id", advanced_alchemy.types.guid.GUID(length=16)),
        sa.column(
            "created_at", advanced_alchemy.types.datetime.DateTimeUTC(timezone=True)
        ),
        sa.column(
            "updated_at", advanced_alchemy.types.datetime.DateTimeUTC(timezone=True)
        ),
    )

    has_orphans = bind.execute(
        sa.select(sa.literal(1))
        .select_from(todos)
        .where(todos.c.list_id.is_(None))
        .limit(1)
    ).first()

    if has_orphans:
        list_id = bind.execute(sa.select(lists.c.id).limit(1)).scalar()
        if list_id is None:
            # Списков ещё нет — создаём «единственный список».
            list_id = uuid.uuid4()
            now = datetime.now(datetime.UTC)
            bind.execute(
                lists.insert().values(id=list_id, created_at=now, updated_at=now)
            )
        bind.execute(
            todos.update().where(todos.c.list_id.is_(None)).values(list_id=list_id)
        )

    # 3. Теперь, когда NULL-значений не осталось, делаем колонку NOT NULL.
    with op.batch_alter_table("todos", schema=None) as batch_op:
        batch_op.alter_column("list_id", nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("todos", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_todos_list_id"))
        batch_op.drop_constraint(
            batch_op.f("fk_todos_list_id_lists"), type_="foreignkey"
        )
        batch_op.drop_column("list_id")
