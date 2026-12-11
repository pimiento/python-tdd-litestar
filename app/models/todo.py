from typing import Annotated

from db.todo import Todo
from litestar.dto import DTOConfig
from litestar.plugins.sqlalchemy import SQLAlchemyDTO

TodoWriteDTO = SQLAlchemyDTO[
    Annotated[Todo, DTOConfig(exclude={"id"}, rename_fields={"text": "item_text"})]
]
