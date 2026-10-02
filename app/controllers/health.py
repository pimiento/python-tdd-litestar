from litestar import Controller, MediaType, get


class HealthController(Controller):
    """Контроллер для получения статуса сервера"""

    @get(
        path=["/статус-сервера", "/статус-сервера/", "/health", "/health/"],
        name="health",
        media_type=MediaType.TEXT,
    )
    async def health(self) -> str:
        """возвращает OK"""
        return "сервер работает"
