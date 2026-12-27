import inspect
from collections.abc import Sequence
from typing import Any, ClassVar, TypeVar

import msgspec
from advanced_alchemy import repository
from advanced_alchemy.base import UUIDv7AuditBase
from advanced_alchemy.exceptions import IntegrityError as AAIntegrityError
from i18n import N_

from .errors import to_validation_error


# Создаём свой базовый класс, чтобы все модели использовали один MetaData
class Base(UUIDv7AuditBase):
    __abstract__ = True

    # имя ограничения БД -> (поле формы, сообщение для пользователя).
    # Наследники перечисляют здесь ограничения, которые нужно показывать
    # понятным flash-сообщением. Обрабатывает их BaseRepository.
    __constraint_errors__: ClassVar[dict[str, tuple[str, str]]] = {}


ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(repository.SQLAlchemyAsyncRepository[ModelT]):
    """Репозиторий, превращающий нарушения известных constraint'ов в ошибки.

    Методы ``*_checked`` ведут себя как одноимённые методы базового
    репозитория (``add``/``add_many``/``update``/``upsert``), но при
    ``IntegrityError`` по ограничению из ``model_type.__constraint_errors__``
    поднимают ``ValidationError`` (его ловит общий handler и показывает flash).
    Прочие ``IntegrityError`` пробрасываются как есть.

    Обычные (не ``*_checked``) методы не переопределяем: это позволяет
    тестам по-прежнему проверять сами ограничения БД через ``IntegrityError``.
    """

    async def _checked(self, method_name: str, *args: Any, **kwargs: Any) -> Any:
        method = getattr(super(), method_name)
        try:
            return await method(*args, **kwargs)
        except AAIntegrityError as exc:
            if (verr := to_validation_error(exc, self.model_type)) is not None:
                raise verr from exc
            raise

    async def add_checked(self, data: ModelT, **kwargs: Any) -> ModelT:
        return await self._checked("add", data, **kwargs)

    async def add_many_checked(
        self, data: Sequence[ModelT], **kwargs: Any
    ) -> Sequence[ModelT]:
        return await self._checked("add_many", data, **kwargs)

    async def update_checked(self, data: ModelT, **kwargs: Any) -> ModelT:
        return await self._checked("update", data, **kwargs)

    async def upsert_checked(self, data: ModelT, **kwargs: Any) -> ModelT:
        return await self._checked("upsert", data, **kwargs)


class BaseStruct(msgspec.Struct):
    async def validate(self) -> dict[str, str]:
        """Семантические правила: русские сообщения, пробелы.

        Поддерживает и синхронные, и асинхронные ``validate_*`` методы:
        результат каждого, если он awaitable, дожидается. Так в проверку можно
        добавить, например, обращение к БД (``async def validate_...``).
        """
        errors: dict[str, str] = {}

        for name in dir(self):
            if not name.startswith("validate_"):
                continue

            field = name.removeprefix("validate_")
            method = getattr(self, name)
            if not callable(method):
                continue

            result = method()
            if inspect.isawaitable(result):
                result = await result

            ok, msg = result
            if not ok:
                errors[field] = msg or N_("Ошибка валидации")

        return errors
