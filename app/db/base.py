from advanced_alchemy.base import UUIDv7AuditBase


# Создаём свой базовый класс, чтобы все модели использовали один MetaData
class Base(UUIDv7AuditBase):
    __abstract__ = True
