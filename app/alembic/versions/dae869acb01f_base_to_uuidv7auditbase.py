"""Base to UUIDv7AuditBase

Revision ID: dae869acb01f
Revises: a1cd6dc5b87a
Create Date: 2026-12-12 07:25:50.013319

"""

import uuid
from collections.abc import Sequence

import advanced_alchemy
import sqlalchemy as sa
from advanced_alchemy.types import (GUID, ORA_JSONB, DateTimeUTC,
                                    EncryptedString, EncryptedText, JsonB,
                                    StoredObject)
from alembic import op

sa.GUID = GUID
sa.DateTimeUTC = DateTimeUTC
sa.JsonB = JsonB
sa.ORA_JSONB = ORA_JSONB
sa.EncryptedString = EncryptedString
sa.EncryptedText = EncryptedText
sa.StoredObject = StoredObject

# revision identifiers, used by Alembic.
revision: str = "dae869acb01f"
down_revision: str | Sequence[str] | None = "a1cd6dc5b87a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # 1. Добавляем столбцы (аудит и временный UUID) в batch-режиме для совместимости с SQLite
    with op.batch_alter_table("todos", schema=None) as batch_op:
        batch_op.add_column(sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "created_at",
                advanced_alchemy.types.datetime.DateTimeUTC(timezone=True),
                nullable=False,
                server_default=sa.text(
                    "CURRENT_TIMESTAMP"
                ),  # Важно для существующих строк
            )
        )
        batch_op.add_column(
            sa.Column(
                "updated_at",
                advanced_alchemy.types.datetime.DateTimeUTC(timezone=True),
                nullable=False,
                server_default=sa.text(
                    "CURRENT_TIMESTAMP"
                ),  # Важно для существующих строк
            )
        )
        # Добавляем временный UUID столбец (nullable, чтобы заполнить)
        batch_op.add_column(
            sa.Column(
                "new_id", advanced_alchemy.types.guid.GUID(length=16), nullable=True
            )
        )

    # 2. Заполняем new_id значениями
    bind = op.get_bind()
    dialect = bind.dialect.name
    # Получаем реальное имя первичного ключа (работает для PG и SQLite)
    # sqlalchemy.inspect() умеет отражать метаданные из БД
    inspector = sa.inspect(bind)
    pk_info = inspector.get_pk_constraint("todos")
    pk_name = pk_info.get("name")

    if dialect == "postgresql":
        # Для PostgreSQL используем нативную функцию
        bind.execute(sa.text("UPDATE todos SET new_id = gen_random_uuid()"))
    else:
        # Для SQLite генерируем UUID через Python
        result = bind.execute(sa.text("SELECT id FROM todos"))
        # Материализуем результат в список, чтобы избежать проблем с курсором при обновлении той же таблицы
        rows = result.fetchall()
        for row in rows:
            new_uuid = str(uuid.uuid4())
            bind.execute(
                sa.text("UPDATE todos SET new_id = :uuid WHERE id = :old_id"),
                {"uuid": new_uuid, "old_id": row[0]},
            )

    # 3. Заменяем первичный ключ
    with op.batch_alter_table("todos", schema=None) as batch_op:
        if pk_name:
            # Удаляем старый первичный ключ
            batch_op.drop_constraint(pk_name, type_="primary")
        # Удаляем старый id
        batch_op.drop_column("id")
        # Переименовываем new_id в id и делаем его NOT NULL
        batch_op.alter_column("new_id", new_column_name="id", nullable=False)
        # Создаем новый первичный ключ
        batch_op.create_primary_key("todos_pkey", ["id"])


def downgrade() -> None:
    """Downgrade schema."""
    # 1. Добавляем временный целочисленный столбец
    with op.batch_alter_table("todos", schema=None) as batch_op:
        batch_op.add_column(sa.Column("old_id", sa.Integer(), nullable=True))

    # 2. Заполняем old_id значениями
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "postgresql":
        # Для PostgreSQL используем оконную функцию row_number() для генерации последовательных id
        bind.execute(
            sa.text(
                "UPDATE todos SET old_id = sub.rn "
                "FROM (SELECT id, row_number() OVER (ORDER BY created_at) AS rn FROM todos) AS sub "
                "WHERE todos.id = sub.id"
            )
        )

        # Сбрасываем последовательность (sequence) для новой колонки, чтобы автоинкремент работал корректно
        bind.execute(
            sa.text(
                "SELECT setval(pg_get_serial_sequence('todos', 'id'), coalesce(max(old_id), 0) + 1, false) FROM todos"
            )
        )
    else:
        # Для SQLite генерируем последовательные id через Python
        result = bind.execute(sa.text("SELECT id FROM todos ORDER BY created_at"))
        rows = result.fetchall()
        for idx, row in enumerate(rows, start=1):
            bind.execute(
                sa.text("UPDATE todos SET old_id = :num WHERE id = :uuid"),
                {"num": idx, "uuid": row[0]},
            )

    # 3. Заменяем UUID первичный ключ обратно на Integer
    with op.batch_alter_table("todos", schema=None) as batch_op:
        # Удаляем старый UUID первичный ключ
        batch_op.drop_constraint("todos_pkey", type_="primary")
        # Удаляем UUID колонку
        batch_op.drop_column("id")
        # Переименовываем old_id в id и делаем его NOT NULL
        batch_op.alter_column("old_id", new_column_name="id", nullable=False)
        # Создаем новый первичный ключ
        batch_op.create_primary_key("todos_pkey", ["id"])

        # 4. Удаляем добавленные в upgrade столбцы аудита
        batch_op.drop_column("updated_at")
        batch_op.drop_column("created_at")
        batch_op.drop_column("sa_orm_sentinel")
