import msgspec
from advanced_alchemy.base import UUIDv7AuditBase
from i18n import N_


# Создаём свой базовый класс, чтобы все модели использовали один MetaData
class Base(UUIDv7AuditBase):
    __abstract__ = True


class BaseStruct(msgspec.Struct):
    def validate(self) -> dict[str, str]:
        """Семантические правила: русские сообщения, пробелы."""
        errors: dict[str, str] = {}

        for name in dir(self):
            if not name.startswith("validate_"):
                continue

            field = name.removeprefix("validate_")
            method = getattr(self, name)
            if not callable(method):
                continue

            ok, msg = method()
            if not ok:
                errors[field] = msg or N_("Ошибка валидации")

        return errors
