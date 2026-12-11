from litestar.plugins.sqlalchemy import repository
from sqlalchemy import Column, Integer, String
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class Todo(Base):
    __tablename__ = "todos"

    id = Column(Integer, primary_key=True, autoincrement=True)
    text = Column(String, nullable=False)


class TodoRepository(repository.SQLAlchemyAsyncRepository[Todo]):
    model_type = Todo
