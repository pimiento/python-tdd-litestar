from typing import Annotated

from db.todo import Todo
from litestar.dto import DTOConfig
from litestar.plugins.sqlalchemy import SQLAlchemyDTO

TodoWriteDTO = SQLAlchemyDTO[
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
