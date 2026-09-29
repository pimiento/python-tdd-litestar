from litestar import Controller, get


class HealthController(Controller):
    """Контроллер для получения статуса сервера"""

    @get(
        path=["/статус-сервера", "/статус-сервера/", "/health", "/health/"],
        name="health",
    )
    async def health(self) -> str:
        """возвращает OK"""
        return "сервер работает"
