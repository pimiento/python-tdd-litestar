from litestar import Controller, MediaType, get


class HealthController(Controller):
    """Контроллер для получения статуса сервера"""

    @get(
        path=[
            "/статус-сервера",
            "/статус-сервера/",
        ],
        name="status",
        media_type=MediaType.TEXT,
    )
    async def status(self) -> str:
        """возвращает OK"""
        return "сервер работает"

    @get(
        path=[
            "/health",
            "/health/",
        ],
        name="health",
        media_type=MediaType.TEXT,
    )
    async def health(self) -> str:
        """возвращает OK"""
        return "OK"
