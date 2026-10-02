import pytest


@pytest.mark.anyio
async def test_health_check(aclient, status_code):
    response = await aclient.get("/health")
    assert response.status_code == status_code.HTTP_200_OK
    assert response.text == "сервер работает"
